"""Unit tests for Pro infrastructure adapters (Free wrappers, repository, Blender runners)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

from pro_studio.domain.errors import (
    ProBlenderError,
    ProDomainError,
    ProEngineUnavailableError,
    ProValidationError,
)
from pro_studio.domain.game_creature import (
    AlbedoProjectionRequest,
    PaintArtifacts,
    PbrBakeRequest,
)
from pro_studio.infrastructure.free_adapters import (
    FreeHunyuanPaintAdapter,
    FreeHunyuanShapeAdapter,
    FreeMultiViewPreparationAdapter,
    FreeQuadRetopologyAdapter,
)
from pro_studio.infrastructure.game_creature_albedo_adapter import FreeProjectionAlbedoAdapter
from pro_studio.infrastructure.game_creature_bake_adapter import BlenderPbrBakeAdapter
from pro_studio.infrastructure.game_creature_repository import FilesystemGameAssetRepository
from studio.domain.entities import PolygonalMesh
from studio.domain.errors import (
    EngineNotReadyError as FreeEngineNotReadyError,
    RetopologyError as FreeRetopologyError,
    ValidationError as FreeValidationError,
)
from studio.domain.value_objects import RetopoMode, VariantKind


class _FakePrepareUseCase:
    def __init__(self, error=None):
        self.error = error
        self.kwargs = None

    def execute(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return ("bundle", "mv")


class TestFreeMultiViewPreparationAdapter(unittest.TestCase):
    def test_forwards_to_free_prepare_views(self):
        fake = _FakePrepareUseCase()
        adapter = FreeMultiViewPreparationAdapter(use_case=fake)
        result = adapter.prepare(
            primary_image="sheet", extra_images={"left": "img"},
            turnaround_sheet=True, swap_left_right=True, remove_bg=False,
        )
        self.assertEqual(result, "bundle")
        self.assertIs(fake.kwargs["variant"], VariantKind.MV)
        self.assertTrue(fake.kwargs["turnaround_sheet"])
        self.assertTrue(fake.kwargs["swap_left_right"])
        self.assertFalse(fake.kwargs["remove_bg"])
        self.assertTrue(fake.kwargs["delight_views"])
        self.assertTrue(fake.kwargs["normalize_views"])
        self.assertEqual(fake.kwargs["extra_images"], {"left": "img"})

    def test_translates_free_errors(self):
        adapter = FreeMultiViewPreparationAdapter(
            use_case=_FakePrepareUseCase(error=FreeValidationError("bad image"))
        )
        with self.assertRaises(ProValidationError):
            adapter.prepare(primary_image="x", extra_images={}, turnaround_sheet=True,
                            swap_left_right=False, remove_bg=True)
        adapter = FreeMultiViewPreparationAdapter(
            use_case=_FakePrepareUseCase(error=RuntimeError("boom"))
        )
        with self.assertRaises(RuntimeError):
            adapter.prepare(primary_image="x", extra_images={}, turnaround_sheet=True,
                            swap_left_right=False, remove_bg=True)


class _FakeEngine:
    def __init__(self, error=None):
        self.error = error
        self.calls = []
        self.unloaded = 0

    def generate(self, image, **kwargs):
        self.calls.append((image, kwargs))
        if self.error:
            raise self.error
        return "high-poly"

    def unload(self):
        self.unloaded += 1


class TestFreeHunyuanShapeAdapter(unittest.TestCase):
    def test_generates_mv_with_spec_kwargs_and_unloads(self):
        engine = _FakeEngine()
        adapter = FreeHunyuanShapeAdapter(engine)
        mesh = adapter.generate_multiview(
            {"front": "a", "back": "b", "left": "c", "right": "d"},
            resolution=448, steps=30, guidance_scale=5.5, seed=7, clean_mesh=True,
        )
        self.assertEqual(mesh, "high-poly")
        image, kwargs = engine.calls[0]
        self.assertEqual(image["front"], "a")
        self.assertEqual(kwargs["variant"], "mv")
        self.assertEqual(kwargs["remove_bg"], False)
        self.assertEqual(kwargs["clean_mesh"], True)
        self.assertEqual(kwargs["max_faces"], 0)
        self.assertEqual(kwargs["resolution"], 448)
        self.assertEqual(kwargs["steps"], 30)
        self.assertEqual(kwargs["guidance_scale"], 5.5)
        self.assertEqual(kwargs["seed"], 7)
        adapter.unload()
        self.assertEqual(engine.unloaded, 1)

    def test_maps_free_engine_errors(self):
        for free_error, pro_error in (
            (FreeEngineNotReadyError("loading"), ProEngineUnavailableError),
            (FreeValidationError("bad"), ProValidationError),
            (FreeRetopologyError("nope"), ProEngineUnavailableError),
        ):
            adapter = FreeHunyuanShapeAdapter(_FakeEngine(error=free_error))
            with self.assertRaises(pro_error):
                adapter.generate_multiview({}, resolution=448, steps=30,
                                           guidance_scale=5.5, seed=1, clean_mesh=True)

    def test_unload_failure_is_swallowed(self):
        engine = _FakeEngine()
        def _boom():
            raise RuntimeError("teardown exploded")
        engine.unload = _boom  # type: ignore[assignment]
        with self.assertLogs("pro_studio.free_adapters", level="WARNING"):
            FreeHunyuanShapeAdapter(engine).unload()


class _FakeRetopologizer:
    def __init__(self, ready=True, error=None):
        self.ready = ready
        self.error = error
        self.calls = []

    def is_cpp_ready(self):
        return self.ready

    def retopologize(self, mesh, config):
        self.calls.append((mesh, config))
        if self.error:
            raise self.error
        return ("low", "metrics")


class TestFreeQuadRetopologyAdapter(unittest.TestCase):
    def test_uses_quad_cpp_with_crease_180_and_spec_defaults(self):
        fake = _FakeRetopologizer()
        adapter = FreeQuadRetopologyAdapter(fake)
        self.assertTrue(adapter.is_ready())
        result = adapter.retopologize_to_quads("high", target_quads=5500)
        self.assertEqual(result, ("low", "metrics"))
        mesh, config = fake.calls[0]
        self.assertEqual(mesh, "high")
        self.assertIs(config.mode, RetopoMode.QUAD_CPP)
        self.assertEqual(config.target_quads, 5500)
        self.assertEqual(config.crease_angle_deg, 180.0)
        self.assertEqual(config.feature_angle_deg, 35.0)
        self.assertEqual(config.max_faces, 0)
        self.assertTrue(config.clean_mesh)
        self.assertEqual(config.smooth_iterations, 5)
        self.assertEqual(config.adaptive_curvature, 0.5)
        self.assertTrue(config.project_surface)
        self.assertIsNone(config.target_height_mm)
        self.assertFalse(config.align_to_floor)

    def test_unavailable_and_error_mapping(self):
        adapter = FreeQuadRetopologyAdapter(_FakeRetopologizer(ready=False))
        with self.assertRaises(ProEngineUnavailableError):
            adapter.retopologize_to_quads("high", target_quads=5500)
        adapter = FreeQuadRetopologyAdapter(
            _FakeRetopologizer(error=FreeRetopologyError("cpp failed"))
        )
        with self.assertRaises(ProEngineUnavailableError):
            adapter.retopologize_to_quads("high", target_quads=5500)


class _FakePainter:
    def __init__(self, write_albedo=True, error=None):
        self.write_albedo = write_albedo
        self.error = error
        self.calls = []

    def paint_mesh(self, mesh_path, reference_images, output_dir):
        self.calls.append((mesh_path, reference_images, output_dir))
        if self.error:
            raise self.error
        painted = Path(output_dir) / f"{Path(mesh_path).stem}_painted.glb"
        painted.write_bytes(b"painted")
        albedo = Path(output_dir) / f"{Path(mesh_path).stem}_albedo.png"
        if self.write_albedo:
            albedo.write_bytes(b"albedo")
        return painted


class TestFreeHunyuanPaintAdapter(unittest.TestCase):
    def test_returns_paint_artifacts_with_albedo(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            low = root / "abc_lowpoly.obj"
            low.write_text("# obj")
            adapter = FreeHunyuanPaintAdapter(_FakePainter(write_albedo=True))
            refs = [root / "abc_front.png", root / "abc_back.png"]
            artifacts = adapter.paint_mesh(low, refs, root)
            self.assertIsInstance(artifacts, PaintArtifacts)
            self.assertTrue(artifacts.painted_mesh_path.name.endswith("_lowpoly_painted.glb"))
            self.assertEqual(artifacts.albedo_png_path, root / "abc_lowpoly_albedo.png")

    def test_missing_albedo_yields_none_and_errors_translate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            low = root / "abc_lowpoly.obj"
            low.write_text("# obj")
            artifacts = FreeHunyuanPaintAdapter(
                _FakePainter(write_albedo=False)
            ).paint_mesh(low, [root / "f.png"], root)
            self.assertIsNone(artifacts.albedo_png_path)
            adapter = FreeHunyuanPaintAdapter(
                _FakePainter(error=FreeValidationError("bad refs"))
            )
            with self.assertRaises(ProValidationError):
                adapter.paint_mesh(low, [root / "f.png"], root)


class _FakeView:
    def __init__(self, slot, image):
        self.slot = SimpleNamespace(value=slot)
        self.image = image


class _FakeBundle:
    def __init__(self, views):
        self.views = views


class _FakeHighMesh:
    def export(self, file_type="glb"):
        assert file_type == "glb"
        return b"glb-bytes"


def _cube_polygonal_mesh():
    verts = np.array(
        [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
         [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], dtype=np.float64
    )
    quads = np.array(
        [[0, 1, 2, 3], [4, 5, 6, 7], [0, 1, 5, 4],
         [2, 3, 7, 6], [0, 3, 7, 4], [1, 2, 6, 5]], dtype=np.int64
    )
    tris = np.zeros((0, 3), dtype=np.int64)
    return PolygonalMesh(vertices=verts, quads=quads, triangles=tris)


class TestFilesystemGameAssetRepository(unittest.TestCase):
    def test_allocate_asset_id_is_uuid(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = FilesystemGameAssetRepository(Path(tmp))
            asset_id = repo.allocate_asset_id()
            self.assertEqual(len(asset_id), 36)
            self.assertEqual(repo.prepare_asset_dir(asset_id), Path(tmp).resolve() / asset_id)

    def test_rejects_traversal_and_invalid_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = FilesystemGameAssetRepository(Path(tmp))
            for bad in ("../evil", "..", "a/b", "not-a-uuid", "", "11111111-2222-3333-4444-55555555555/../x"):
                with self.assertRaises(ProValidationError):
                    repo.prepare_asset_dir(bad)
            with self.assertRaises(ProValidationError):
                repo.public_url("11111111-2222-3333-4444-555555555555", "../secret")
            with self.assertRaises(ProValidationError):
                repo.public_url("11111111-2222-3333-4444-555555555555", "")
            self.assertEqual(
                repo.public_url("11111111-2222-3333-4444-555555555555", "a.glb"),
                "/pro-outputs/11111111-2222-3333-4444-555555555555/a.glb",
            )

    def test_save_views_high_low_and_view_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = FilesystemGameAssetRepository(Path(tmp))
            asset_id = "11111111-2222-3333-4444-555555555555"
            bundle = _FakeBundle([
                _FakeView("front", Image.new("RGB", (8, 8), (255, 0, 0))),
                _FakeView("back", Image.new("RGB", (8, 8), (0, 255, 0))),
                _FakeView("top", Image.new("RGB", (8, 8), (0, 0, 255))),
            ])
            out_dir = repo.save_views(asset_id, bundle)
            self.assertEqual(out_dir, Path(tmp).resolve() / asset_id)
            self.assertTrue((out_dir / f"{asset_id}_front.png").is_file())
            self.assertTrue((out_dir / f"{asset_id}_back.png").is_file())
            self.assertFalse((out_dir / f"{asset_id}_top.png").exists())
            self.assertEqual(repo.view_image_path(asset_id, "front"), out_dir / f"{asset_id}_front.png")
            with self.assertRaises(ProValidationError):
                repo.view_image_path(asset_id, "side")
            high = repo.save_high_poly(asset_id, _FakeHighMesh())
            self.assertEqual(high.name, f"{asset_id}_highpoly.glb")
            self.assertEqual(high.read_bytes(), b"glb-bytes")
            low = repo.save_low_poly(asset_id, _cube_polygonal_mesh())
            self.assertEqual(low.name, f"{asset_id}_lowpoly.obj")
            text = low.read_text(encoding="utf-8")
            self.assertEqual(sum(1 for ln in text.splitlines() if ln.startswith("v ")), 8)
            self.assertEqual(sum(1 for ln in text.splitlines() if ln.startswith("f ")), 6)
            self.assertIn("s 1", text)  # crease_angle_deg=180 -> smooth shading block
            with self.assertRaises(ProDomainError):
                repo.save_low_poly(asset_id, object())
            with self.assertRaises(ProDomainError):
                repo.save_high_poly(asset_id, object())


class _RecordingRunner:
    """Fake subprocess runner that records the command and optionally writes outputs."""

    def __init__(self, returncode=0, on_run=None, stderr=""):
        self.calls = []
        self.returncode = returncode
        self.on_run = on_run
        self.stderr = stderr

    def __call__(self, cmd, **kwargs):
        self.calls.append((cmd, kwargs))
        if self.on_run is not None:
            self.on_run(cmd)
        return SimpleNamespace(returncode=self.returncode, stdout="", stderr=self.stderr)


def _script_args(cmd):
    return cmd[cmd.index("--") + 1 :]


class TestFreeProjectionAlbedoAdapter(unittest.TestCase):
    def _request(self, root):
        low = root / "abc_lowpoly.obj"
        low.write_text("# obj")
        views = root / "views"
        views.mkdir(exist_ok=True)
        return AlbedoProjectionRequest(
            low_poly_path=low, views_dir=views, prefix="abc",
            out_projected_blend_path=root / "abc_projected.blend",
            out_albedo_png_path=root / "abc_albedo.png",
        )

    def test_runs_free_projection_script_with_spec_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "setup_blender_projection.py"
            script.write_text("# blender script")
            req = self._request(root)

            def _on_run(cmd):
                req.out_albedo_png_path.write_bytes(b"png")

            runner = _RecordingRunner(on_run=_on_run)
            adapter = FreeProjectionAlbedoAdapter(
                blender_bin="/usr/bin/blender", runner=runner, script_path=script
            )
            self.assertTrue(adapter.is_available())
            result = adapter.project_albedo(req)
            self.assertEqual(result, req.out_albedo_png_path)
            cmd, kwargs = runner.calls[0]
            self.assertEqual(cmd[0], "/usr/bin/blender")
            self.assertIn("--background", cmd)
            self.assertIn("--factory-startup", cmd)
            self.assertIn(str(script.resolve()), cmd)
            self.assertTrue(kwargs["capture_output"])
            args = _script_args(cmd)
            for flag, value in (
                ("--obj", str(req.low_poly_path)), ("--views-dir", str(req.views_dir)),
                ("--prefix", "abc"), ("--out", str(req.out_projected_blend_path)),
                ("--out-albedo", str(req.out_albedo_png_path)),
                ("--bake-res", "2048"), ("--chroma-boost", "1.15"),
            ):
                self.assertEqual(args[args.index(flag) + 1], value, flag)

    def test_failures_raise_pro_blender_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "setup_blender_projection.py"
            script.write_text("# blender script")
            req = self._request(root)
            adapter = FreeProjectionAlbedoAdapter(
                blender_bin="/usr/bin/blender",
                runner=_RecordingRunner(returncode=1, stderr="boom"),
                script_path=script,
            )
            with self.assertRaises(ProBlenderError) as ctx:
                adapter.project_albedo(req)
            self.assertIn("setup_blender_projection.py", str(ctx.exception))
            adapter_missing = FreeProjectionAlbedoAdapter(
                blender_bin="/usr/bin/blender",
                runner=_RecordingRunner(),
                script_path=script,
            )
            req.low_poly_path.unlink()
            with self.assertRaises(ProBlenderError):
                adapter_missing.project_albedo(req)
            adapter_no_blender = FreeProjectionAlbedoAdapter(
                blender_bin="", runner=_RecordingRunner(), script_path=script
            )
            with self.assertRaises(ProBlenderError):
                adapter_no_blender.project_albedo(self._request(root))


class TestBlenderPbrBakeAdapter(unittest.TestCase):
    def _request(self, root, *, fbx=False, projected=True, low_poly=False):
        high = root / "h.obj"
        high.write_bytes(b"obj")
        albedo = root / "a.png"
        albedo.write_bytes(b"png")
        blend = root / "p.blend"
        low = root / "l.glb"
        if projected:
            blend.write_bytes(b"blend")
        if low_poly:
            low.write_bytes(b"glb")
        return PbrBakeRequest(
            high_poly_path=high,
            albedo_png_path=albedo,
            out_glb_path=root / "out.glb",
            out_normal_png_path=root / "normal.png",
            out_ao_png_path=root / "ao.png",
            projected_blend_path=blend if projected else None,
            low_poly_path=low if low_poly else None,
            out_fbx_path=(root / "out.fbx") if fbx else None,
            roughness=0.45,
            height_m=1.5,
        )

    def test_build_args_and_bake_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "blender_game_creature.py"
            script.write_text("# script")
            req = self._request(root, fbx=True)

            def _on_run(cmd):
                for path in (
                    req.out_glb_path, req.out_normal_png_path,
                    req.out_ao_png_path, req.out_fbx_path,
                ):
                    path.write_bytes(b"x")

            runner = _RecordingRunner(on_run=_on_run)
            adapter = BlenderPbrBakeAdapter(
                blender_bin="/usr/bin/blender", runner=runner, script_path=script
            )
            self.assertTrue(adapter.is_available())
            artifacts = adapter.bake_and_export(req)
            self.assertEqual(artifacts.glb_path, req.out_glb_path)
            self.assertEqual(artifacts.normal_map_path, req.out_normal_png_path)
            self.assertEqual(artifacts.ao_map_path, req.out_ao_png_path)
            self.assertEqual(artifacts.fbx_path, req.out_fbx_path)
            args = _script_args(runner.calls[0][0])
            expected = {
                "--high-poly": str(req.high_poly_path), "--albedo": str(req.albedo_png_path),
                "--out": str(req.out_glb_path), "--out-normal": str(req.out_normal_png_path),
                "--out-ao": str(req.out_ao_png_path), "--roughness": "0.450",
                "--height-m": "1.5000", "--normal-size": "2048", "--ao-size": "2048",
                "--ao-samples": "16", "--cage-extrusion": "0.0200",
                "--max-ray-distance": "0.0500",
                "--projected-blend": str(req.projected_blend_path),
                "--out-fbx": str(req.out_fbx_path),
            }
            for flag, value in expected.items():
                self.assertEqual(args[args.index(flag) + 1], value, flag)
            self.assertNotIn("--low-poly", args)

    def test_bake_failures_raise_pro_blender_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "blender_game_creature.py"
            script.write_text("# script")
            req = self._request(root, projected=False, low_poly=True)
            args = BlenderPbrBakeAdapter(script_path=script).build_args(req)
            self.assertIn("--low-poly", args)
            self.assertNotIn("--projected-blend", args)
            # runner exits 0 but produces nothing -> missing outputs error
            adapter = BlenderPbrBakeAdapter(
                blender_bin="/usr/bin/blender", runner=_RecordingRunner(), script_path=script
            )
            with self.assertRaises(ProBlenderError):
                adapter.bake_and_export(req)
            # requested FBX not created -> explicit error
            def _no_fbx(cmd):
                for path in (req.out_glb_path, req.out_normal_png_path, req.out_ao_png_path):
                    path.write_bytes(b"x")
            req_fbx = self._request(root, fbx=True, projected=False, low_poly=True)
            adapter_fbx = BlenderPbrBakeAdapter(
                blender_bin="/usr/bin/blender", runner=_RecordingRunner(on_run=_no_fbx), script_path=script
            )
            with self.assertRaises(ProBlenderError) as ctx:
                adapter_fbx.bake_and_export(req_fbx)
            self.assertIn("FBX", str(ctx.exception))
            # default script path must exist (Pro bpy script)
            self.assertTrue(BlenderPbrBakeAdapter()._script().is_file())


if __name__ == "__main__":
    unittest.main()
