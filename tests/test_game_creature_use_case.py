"""Unit tests for GameCreatureUseCase orchestration with pure in-memory fakes."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pro_studio.application.dtos import GameCreatureCommand
from pro_studio.application.use_cases.generate_game_creature import GameCreatureUseCase
from pro_studio.domain.errors import (
    ProBlenderError,
    ProEngineUnavailableError,
    ProValidationError,
)
from pro_studio.domain.game_creature import (
    GAME_CREATURE_CHROMA_BOOST,
    GameCreatureConfig,
    PaintArtifacts,
    PbrBakeArtifacts,
    RoughnessStyle,
    TextureSource,
)
from pro_studio.domain.game_presets import EntityType, ExportSettings, TargetEngine


class _FakeBundle:
    def __init__(self, slots=("front", "back", "left", "right")):
        self.slot_names = tuple(slots)

    def as_image_dict(self):
        return {slot: f"img-{slot}" for slot in self.slot_names}


class _FakeMetrics:
    def __init__(self, quads=5500, tris=20):
        self.faces = quads + tris
        self.quad_count = quads
        self.tri_count = tris
        self.quad_ratio = round(quads / (quads + tris), 4)
        self.is_watertight = True
        self.is_manifold = True
        self.retopo_mode = "quad_cpp"

    def to_topology_dict(self):
        return {
            "retopo_mode": "quad_cpp",
            "quad_count": self.quad_count,
            "tri_count": self.tri_count,
            "quad_ratio": self.quad_ratio,
            "is_watertight": self.is_watertight,
        }


class _FakeViews:
    def __init__(self, slots=("front", "back", "left", "right"), error=None):
        self.slots = slots
        self.error = error
        self.calls = []

    def prepare(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return _FakeBundle(self.slots)


class _FakeShape:
    def __init__(self, faces=40000):
        self.faces = [None] * faces
        self.generate_calls = []
        self.unloaded = 0

    def generate_multiview(self, image_dict, **kwargs):
        self.generate_calls.append((image_dict, kwargs))
        return self

    def unload(self):
        self.unloaded += 1


class _FakeRetopo:
    def __init__(self, metrics=None, error=None):
        self.metrics = metrics or _FakeMetrics()
        self.error = error
        self.calls = []

    def is_ready(self):
        return True

    def retopologize_to_quads(self, mesh, *, target_quads):
        self.calls.append((mesh, target_quads))
        if self.error:
            raise self.error
        return ("low-mesh", self.metrics)


class _FakeAlbedo:
    def __init__(self, error=None):
        self.error = error
        self.requests = []

    def project_albedo(self, request):
        self.requests.append(request)
        if self.error:
            raise self.error
        request.out_projected_blend_path.parent.mkdir(parents=True, exist_ok=True)
        request.out_projected_blend_path.write_bytes(b"blend")
        request.out_albedo_png_path.write_bytes(b"png")
        return request.out_albedo_png_path


class _FakePbr:
    def __init__(self, error=None, emit_fbx=True):
        self.error = error
        self.emit_fbx = emit_fbx
        self.requests = []

    def bake_and_export(self, request):
        self.requests.append(request)
        if self.error:
            raise self.error
        request.out_glb_path.write_bytes(b"glb")
        request.out_normal_png_path.write_bytes(b"normal")
        request.out_ao_png_path.write_bytes(b"ao")
        if request.out_fbx_path is not None and self.emit_fbx:
            request.out_fbx_path.write_bytes(b"fbx")
        return PbrBakeArtifacts(
            glb_path=request.out_glb_path,
            normal_map_path=request.out_normal_png_path,
            ao_map_path=request.out_ao_png_path,
            fbx_path=request.out_fbx_path if self.emit_fbx else None,
        )


class _FakeRepo:
    def __init__(self, root: Path, asset_id: str = "11111111-2222-3333-4444-555555555555"):
        self.root = root
        self.asset_id = asset_id
        self.saved = {}

    def allocate_asset_id(self):
        return self.asset_id

    def prepare_asset_dir(self, asset_id):
        path = self.root / asset_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def save_views(self, asset_id, bundle):
        path = self.prepare_asset_dir(asset_id)
        for slot in bundle.slot_names:
            (path / f"{asset_id}_{slot}.png").write_bytes(b"view")
        self.saved["views_dir"] = path
        return path

    def view_image_path(self, asset_id, slot):
        return self.prepare_asset_dir(asset_id) / f"{asset_id}_{slot}.png"

    def save_high_poly(self, asset_id, mesh):
        path = self.prepare_asset_dir(asset_id) / f"{asset_id}_highpoly.glb"
        path.write_bytes(b"high")
        self.saved["high"] = path
        return path

    def save_low_poly(self, asset_id, mesh):
        path = self.prepare_asset_dir(asset_id) / f"{asset_id}_lowpoly.obj"
        path.write_bytes(b"low")
        self.saved["low"] = path
        return path

    def public_url(self, asset_id, filename):
        return f"/pro-outputs/{asset_id}/{filename}"


class _FakePainter:
    def __init__(self, with_albedo=True):
        self.with_albedo = with_albedo
        self.calls = []

    def paint_mesh(self, mesh_path, reference_images, output_dir):
        self.calls.append((mesh_path, list(reference_images), output_dir))
        painted = Path(output_dir) / f"{Path(mesh_path).stem}_painted.glb"
        painted.write_bytes(b"painted")
        albedo = Path(output_dir) / f"{Path(mesh_path).stem}_albedo.png"
        if self.with_albedo:
            albedo.write_bytes(b"albedo")
            return PaintArtifacts(painted_mesh_path=painted, albedo_png_path=albedo)
        return PaintArtifacts(painted_mesh_path=painted, albedo_png_path=None)


class _FakeProgress:
    def __init__(self):
        self.events = []

    def start(self, stage="", detail=""):
        self.events.append(("start", stage))

    def update(self, *, stage, percent, stage_percent=0.0, detail=""):
        self.events.append(("update", stage, percent))

    def finish(self, stage="", detail=""):
        self.events.append(("finish", stage, detail))


def _creature_config(**overrides):
    base = dict(
        entity_type=EntityType.CREATURE,
        export=ExportSettings(target_engine=TargetEngine.UNITY, export_fbx=True),
        target_quads=5200,
        height_m=1.25,
        roughness_style=RoughnessStyle.PLASTIC_LEATHER,
    )
    base.update(overrides)
    return GameCreatureConfig(**base)


def _build_uc(root: Path, *, config=None, views=None, retopo=None, albedo=None, pbr=None, painter=None):
    shape = _FakeShape()
    progress = _FakeProgress()
    deps = dict(
        views=views or _FakeViews(),
        shape_generator_provider=lambda: shape,
        retopologizer=retopo or _FakeRetopo(),
        albedo_projector=albedo or _FakeAlbedo(),
        pbr_baker=pbr or _FakePbr(),
        repository=_FakeRepo(root),
        texture_painter=painter,
        progress=progress,
    )
    return GameCreatureUseCase(**deps), shape, progress, deps


class TestGameCreatureUseCase(unittest.TestCase):
    def _cmd(self, config=None):
        return GameCreatureCommand(
            primary_image="sheet",
            config=config or _creature_config(),
            turnaround_sheet=True,
            swap_left_right=True,
            source_filename="golem.png",
        )

    def test_happy_path_4view_projection_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            uc, shape, progress, deps = _build_uc(Path(tmp))
            dto = uc.execute(self._cmd())
            self.assertEqual(dto.entity_type, "creature")
            self.assertEqual(dto.target_engine, "unity")
            self.assertEqual(dto.format, "glb")
            self.assertEqual(dto.roughness, 0.45)
            self.assertEqual(dto.height_m, 1.25)
            self.assertEqual(dto.high_poly_faces, 40000)
            self.assertEqual(dto.quad_count, 5500)
            self.assertEqual(dto.tri_count, 20)
            self.assertEqual(dto.triangle_equivalent, 11020)
            self.assertEqual(dto.max_triangles, 12000)
            self.assertTrue(dto.within_triangle_budget)
            self.assertIsNotNone(dto.fbx_url)
            self.assertTrue(dto.download_url.startswith("/pro-outputs/"))
            self.assertEqual(shape.unloaded, 1)
            views_kwargs = deps["views"].calls[0]
            self.assertTrue(views_kwargs["turnaround_sheet"])
            self.assertTrue(views_kwargs["swap_left_right"])
            self.assertEqual(deps["views"].calls[0]["primary_image"], "sheet")
            (_, gen_kwargs) = shape.generate_calls[0]
            self.assertEqual(gen_kwargs["resolution"], 448)
            self.assertEqual(gen_kwargs["steps"], 30)
            self.assertEqual(gen_kwargs["seed"], 1234)
            self.assertTrue(gen_kwargs["clean_mesh"])
            self.assertEqual(deps["retopologizer"].calls[0][1], 5200)
            albedo_req = deps["albedo_projector"].requests[0]
            self.assertEqual(albedo_req.chroma_boost, GAME_CREATURE_CHROMA_BOOST)
            self.assertEqual(albedo_req.prefix, "11111111-2222-3333-4444-555555555555")
            bake_req = deps["pbr_baker"].requests[0]
            self.assertEqual(bake_req.roughness, 0.45)
            self.assertEqual(bake_req.height_m, 1.25)
            self.assertIsNotNone(bake_req.projected_blend_path)
            self.assertIsNone(bake_req.low_poly_path)
            self.assertIsNotNone(bake_req.out_fbx_path)
            self.assertEqual(bake_req.pbr.normal_map_size, 2048)
            self.assertEqual(bake_req.pbr.ao_samples, 16)
            self.assertEqual(progress.events[0][0], "start")
            self.assertEqual(progress.events[-1], ("finish", "Completed", dto.filename))
            self.assertTrue(any(ev[0] == "update" for ev in progress.events))
            self.assertTrue(any("Low-Poly Retopology (quad_cpp)" in ev[1] for ev in progress.events if ev[0] == "update"))

    def test_requires_all_four_views(self):
        with tempfile.TemporaryDirectory() as tmp:
            uc, _, progress, deps = _build_uc(Path(tmp), views=_FakeViews(slots=("front", "back")))
            with self.assertRaises(ProValidationError) as ctx:
                uc.execute(self._cmd())
            self.assertIn("missing: left, right", str(ctx.exception))
            self.assertEqual(deps["albedo_projector"].requests, [])
            self.assertEqual(progress.events[-1][0], "finish")
            self.assertEqual(progress.events[-1][1], "Failed")

    def test_shape_generator_unloaded_when_generation_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            uc, shape, progress, _ = _build_uc(Path(tmp))

            def _boom(image_dict, **kwargs):
                raise RuntimeError("cuda oom")

            shape.generate_multiview = _boom  # type: ignore[assignment]
            with self.assertRaises(RuntimeError):
                uc.execute(self._cmd())
            self.assertEqual(shape.unloaded, 1)
            self.assertEqual(progress.events[-1][1], "Failed")

    def test_hunyuan_paint_texture_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            painter = _FakePainter(with_albedo=True)
            cfg = _creature_config(texture_source=TextureSource.HUNYUAN_PAINT)
            uc, _, _, deps = _build_uc(Path(tmp), config=cfg, painter=painter)
            dto = uc.execute(self._cmd(cfg))
            self.assertEqual(dto.texture_source, "hunyuan_paint")
            self.assertEqual(deps["albedo_projector"].requests, [])
            self.assertEqual(len(painter.calls), 1)
            low_path, refs, out_dir = painter.calls[0]
            self.assertTrue(str(low_path).endswith("_lowpoly.obj"))
            self.assertEqual([p.name for p in refs], [
                "11111111-2222-3333-4444-555555555555_front.png",
                "11111111-2222-3333-4444-555555555555_back.png",
                "11111111-2222-3333-4444-555555555555_left.png",
                "11111111-2222-3333-4444-555555555555_right.png",
            ])
            self.assertEqual(len(refs), 4)
            bake_req = deps["pbr_baker"].requests[0]
            self.assertIsNone(bake_req.projected_blend_path)
            self.assertIsNotNone(bake_req.low_poly_path)
            self.assertTrue(str(bake_req.low_poly_path).endswith("_painted.glb"))
            self.assertTrue(str(bake_req.albedo_png_path).endswith("_lowpoly_albedo.png"))

    def test_hunyuan_paint_missing_albedo_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            painter = _FakePainter(with_albedo=False)
            cfg = _creature_config(texture_source=TextureSource.HUNYUAN_PAINT)
            uc, _, _, deps = _build_uc(Path(tmp), config=cfg, painter=painter)
            with self.assertRaises(ProEngineUnavailableError):
                uc.execute(self._cmd(cfg))
            self.assertEqual(deps["pbr_baker"].requests, [])

    def test_hunyuan_paint_without_painter_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _creature_config(texture_source=TextureSource.HUNYUAN_PAINT)
            uc, _, _, _ = _build_uc(Path(tmp), config=cfg, painter=None)
            with self.assertRaises(ProEngineUnavailableError):
                uc.execute(self._cmd(cfg))

    def test_blender_bake_error_propagates_and_marks_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            uc, _, progress, _ = _build_uc(Path(tmp), pbr=_FakePbr(error=ProBlenderError("blender exploded")))
            with self.assertRaises(ProBlenderError):
                uc.execute(self._cmd())
            self.assertEqual(progress.events[-1][:2], ("finish", "Failed"))

    def test_invalid_command_config_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            uc, _, _, _ = _build_uc(Path(tmp))
            with self.assertRaises(ProValidationError):
                uc.execute(GameCreatureCommand(primary_image="x", config={"entity_type": "prop"}))  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
