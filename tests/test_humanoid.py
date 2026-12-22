"""CPU-only unit and API tests for B2 Phase 1 modular humanoids (no Blender execution)."""

from __future__ import annotations

import ast
import json
import logging
import math
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from pro_studio.api.app_factory import create_pro_app
from pro_studio.api.humanoid_routes import create_humanoid_router
from pro_studio.application.humanoid_dtos import GenerateHumanoidCommand
from pro_studio.application.use_cases.generate_humanoid import GenerateHumanoidUseCase
from pro_studio.domain.errors import (
    ProBlenderError,
    ProDomainError,
    ProEngineUnavailableError,
    ProValidationError,
)
from pro_studio.domain.humanoid import (
    HumanoidMetrics,
    HumanoidMorphology,
    HumanoidRigType,
    HumanoidSpec,
    HumanoidTargetEngine,
)
from pro_studio.infrastructure.humanoid_repository import FilesystemHumanoidRepository
from pro_studio.infrastructure.mpfb2_blender_adapter import (
    EXIT_MPFB_UNAVAILABLE,
    Mpfb2BlenderAdapter,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent
_FORBIDDEN_IMPORTS = {"bpy", "torch", "hy3dgen", "hunyuan3d", "trimesh"}


class _UnconfiguredGemini:
    is_configured = False


class _FakeHumanoidGenerator:
    """Fake HumanoidGeneratorPort that never spawns Blender."""

    def __init__(
        self,
        *,
        available: bool = True,
        reason: str | None = None,
        error: Exception | None = None,
        warnings: tuple[str, ...] = (),
    ) -> None:
        self._available = available
        self._reason = reason
        self._error = error
        self._warnings = warnings
        self.calls: list[tuple[HumanoidSpec, Path]] = []

    def availability(self) -> dict:
        return {
            "blender_available": self._available,
            "mpfb2_available": self._available,
            "reason": self._reason,
        }

    def generate(self, spec: HumanoidSpec, out_dir: Path) -> HumanoidMetrics:
        self.calls.append((spec, out_dir))
        if self._error is not None:
            raise self._error
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "humanoid.glb").write_bytes(b"glTF-fake-data")
        files = ["humanoid.glb"]
        if spec.export_fbx:
            (out_dir / "humanoid.fbx").write_bytes(b"Kaydara-fake-fbx")
            files.append("humanoid.fbx")
        bones = 0 if spec.rig_type == HumanoidRigType.NONE else 53
        return HumanoidMetrics(
            verts=13380,
            tris=26756,
            bones=bones,
            height_m=spec.morphology.height_m,
            rig_type=spec.rig_type.value,
            files=tuple(files),
            warnings=self._warnings,
        )


def _assert_no_forbidden_imports(testcase: unittest.TestCase, paths: list[Path]) -> None:
    for file_path in paths:
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".", 1)[0].lower()
                    testcase.assertNotIn(
                        root, _FORBIDDEN_IMPORTS, f"Forbidden import '{alias.name}' in {file_path}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".", 1)[0].lower()
                testcase.assertNotIn(
                    root, _FORBIDDEN_IMPORTS, f"Forbidden import '{node.module}' in {file_path}"
                )


class TestHumanoidIsolation(unittest.TestCase):
    """Ensures zero bpy/torch/hy3dgen/trimesh imports in domain, application, api, and host adapter."""

    def test_ast_isolation(self) -> None:
        files = [
            _REPO_ROOT / "pro_studio" / "domain" / "humanoid.py",
            _REPO_ROOT / "pro_studio" / "domain" / "humanoid_ports.py",
            _REPO_ROOT / "pro_studio" / "application" / "humanoid_dtos.py",
            _REPO_ROOT / "pro_studio" / "application" / "use_cases" / "generate_humanoid.py",
            _REPO_ROOT / "pro_studio" / "api" / "humanoid_schemas.py",
            _REPO_ROOT / "pro_studio" / "api" / "humanoid_routes.py",
            _REPO_ROOT / "pro_studio" / "infrastructure" / "mpfb2_blender_adapter.py",
            _REPO_ROOT / "pro_studio" / "infrastructure" / "humanoid_repository.py",
        ]
        _assert_no_forbidden_imports(self, files)


class TestHumanoidDomain(unittest.TestCase):
    """Direct validation tests for morphology, rig, engine, spec, and metrics VOs."""

    def test_morphology_accepts_defaults_and_boundaries(self) -> None:
        default = HumanoidMorphology()
        self.assertEqual(default.height_m, 1.75)
        self.assertEqual(set(default.to_macro_dict().keys()), {"gender", "age", "muscle", "weight", "proportions"})

        low = HumanoidMorphology(gender=0.0, age=0.0, muscle=0.0, weight=0.0, proportions=0.0, height_m=1.2)
        high = HumanoidMorphology(gender=1.0, age=1.0, muscle=1.0, weight=1.0, proportions=1.0, height_m=2.2)
        self.assertEqual(low.height_m, 1.2)
        self.assertEqual(high.height_m, 2.2)

    def test_morphology_rejects_invalid_values(self) -> None:
        cases = (
            {"gender": -0.01},
            {"age": 1.01},
            {"muscle": True},
            {"weight": math.nan},
            {"proportions": math.inf},
            {"height_m": 1.19},
            {"height_m": 2.21},
            {"height_m": False},
            {"height_m": "1.75"},
        )
        for kwargs in cases:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ProValidationError):
                    HumanoidMorphology(**kwargs)

    def test_rig_and_engine_parsing(self) -> None:
        self.assertEqual(HumanoidRigType.parse(" GAME_ENGINE "), HumanoidRigType.GAME_ENGINE)
        self.assertEqual(HumanoidRigType.parse("mixamo"), HumanoidRigType.MIXAMO)
        self.assertEqual(HumanoidRigType.parse("none"), HumanoidRigType.NONE)
        self.assertEqual(HumanoidTargetEngine.parse("godot"), HumanoidTargetEngine.GODOT)
        self.assertEqual(HumanoidTargetEngine.parse("unity"), HumanoidTargetEngine.UNITY)
        self.assertEqual(HumanoidTargetEngine.parse("universal_glb"), HumanoidTargetEngine.UNIVERSAL_GLB)
        with self.assertRaises(ProValidationError):
            HumanoidRigType.parse("nonexistent_rig")
        with self.assertRaises(ProValidationError):
            HumanoidTargetEngine.parse("unreal_legacy")

    def test_spec_and_metrics_validation(self) -> None:
        spec = HumanoidSpec(
            morphology=HumanoidMorphology(gender=0.2, height_m=1.82),
            rig_type=HumanoidRigType.MIXAMO,
            target_engine=HumanoidTargetEngine.UNITY,
            export_fbx=True,
        )
        cfg = spec.to_worker_config()
        self.assertEqual(cfg["height_m"], 1.82)
        self.assertEqual(cfg["rig_type"], "mixamo")
        self.assertTrue(cfg["export_fbx"])

        with self.assertRaises(ProValidationError):
            HumanoidSpec(export_fbx="yes")  # type: ignore[arg-type]

        metrics = HumanoidMetrics.from_dict(
            {
                "verts": 13380,
                "tris": 26756,
                "bones": 53,
                "height_m": 1.82,
                "rig_type": "mixamo",
                "files": ["humanoid.glb", "humanoid.fbx"],
            }
        )
        self.assertEqual(metrics.files, ("humanoid.glb", "humanoid.fbx"))
        self.assertEqual(metrics.warnings, ())

        with_warnings = HumanoidMetrics.from_dict(
            {
                "verts": 13380,
                "tris": 26756,
                "bones": 53,
                "height_m": 1.82,
                "rig_type": "mixamo",
                "files": ["humanoid.glb"],
                "warnings": ["  bake enhanced skin  ", ""],
            }
        )
        self.assertEqual(with_warnings.warnings, ("bake enhanced skin",))

        for bad_payload in (
            {"verts": 1},
            {"verts": -1, "tris": 1, "bones": 0, "height_m": 1.7, "rig_type": "none", "files": ["humanoid.glb"]},
            {"verts": 1, "tris": 1, "bones": 0, "height_m": 1.7, "rig_type": "none", "files": ["../evil.glb"]},
            {"verts": 1, "tris": 1, "bones": 0, "height_m": 1.7, "rig_type": "none", "files": ["humanoid.fbx"]},
            {
                "verts": 1,
                "tris": 1,
                "bones": 0,
                "height_m": 1.7,
                "rig_type": "none",
                "files": ["humanoid.glb"],
                "warnings": "not-a-list",
            },
            {
                "verts": 1,
                "tris": 1,
                "bones": 0,
                "height_m": 1.7,
                "rig_type": "none",
                "files": ["humanoid.glb"],
                "warnings": [123],
            },
        ):
            with self.subTest(bad_payload=bad_payload):
                with self.assertRaises(ProValidationError):
                    HumanoidMetrics.from_dict(bad_payload)


class TestHumanoidRepositoryAndAdapter(unittest.TestCase):
    """Covers UUID anti-traversal guards and Mpfb2BlenderAdapter subprocess contract."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.repo = FilesystemHumanoidRepository(self.root / "pro")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_repository_uuid_and_filename_guards(self) -> None:
        uid = self.repo.allocate_asset_id()
        asset_dir = self.repo.prepare_asset_dir(uid)
        self.assertEqual(asset_dir.parent, self.repo.root_dir)
        self.assertEqual(self.repo.public_url(uid, "humanoid.glb"), f"/pro-outputs/humanoids/{uid}/humanoid.glb")
        self.assertEqual(self.repo.public_url(uid, "humanoid.fbx"), f"/pro-outputs/humanoids/{uid}/humanoid.fbx")

        for bad_id in ("", "../etc", "not-a-uuid", f"{uid}/sub", f"{uid}\\sub"):
            with self.subTest(bad_id=bad_id):
                with self.assertRaises(ProValidationError):
                    self.repo.prepare_asset_dir(bad_id)

        for bad_file in ("", "../secret.glb", "sub/humanoid.glb", "evil.exe", "other.glb"):
            with self.subTest(bad_file=bad_file):
                with self.assertRaises(ProValidationError):
                    self.repo.public_url(uid, bad_file)

    def test_adapter_happy_path_and_flags(self) -> None:
        captured: list[list[str]] = []

        def fake_runner(cmd, **kwargs):
            captured.append(list(cmd))
            out_dir = Path(cmd[cmd.index("--out-dir") + 1])
            metrics_path = Path(cmd[cmd.index("--metrics") + 1])
            (out_dir / "humanoid.glb").write_bytes(b"glb")
            (out_dir / "humanoid.fbx").write_bytes(b"fbx")
            metrics_path.write_text(
                json.dumps(
                    {
                        "verts": 13380,
                        "tris": 26756,
                        "bones": 53,
                        "height_m": 1.75,
                        "rig_type": "game_engine",
                        "files": ["humanoid.glb", "humanoid.fbx"],
                    }
                ),
                encoding="utf-8",
            )
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        adapter = Mpfb2BlenderAdapter(
            blender_bin="/fake/blender",
            runner=fake_runner,
            addon_probe=lambda: True,
            timeout_s=120,
        )
        out_dir = self.root / "out"
        metrics = adapter.generate(HumanoidSpec(export_fbx=True), out_dir)
        self.assertEqual(metrics.bones, 53)
        self.assertEqual(len(captured), 1)
        cmd = captured[0]
        self.assertNotIn("--factory-startup", cmd)
        self.assertIn("--python-exit-code", cmd)
        self.assertEqual(cmd[cmd.index("--python-exit-code") + 1], "1")

    def test_adapter_error_mapping(self) -> None:
        out_dir = self.root / "out_err"
        no_addon = Mpfb2BlenderAdapter(blender_bin="/fake/blender", addon_probe=lambda: False)
        with self.assertRaises(ProEngineUnavailableError):
            no_addon.generate(HumanoidSpec(), out_dir)

        exit2 = Mpfb2BlenderAdapter(
            blender_bin="/fake/blender",
            addon_probe=lambda: True,
            runner=lambda *a, **kw: SimpleNamespace(returncode=EXIT_MPFB_UNAVAILABLE, stdout="", stderr="missing"),
        )
        with self.assertRaises(ProEngineUnavailableError):
            exit2.generate(HumanoidSpec(), out_dir)

        def timeout_runner(*args, **kwargs):
            raise subprocess.TimeoutExpired(cmd=args[0], timeout=15)

        timed_out = Mpfb2BlenderAdapter(
            blender_bin="/fake/blender",
            addon_probe=lambda: True,
            runner=timeout_runner,
            timeout_s=15,
        )
        with self.assertRaises(ProBlenderError):
            timed_out.generate(HumanoidSpec(), out_dir)

        no_metrics = Mpfb2BlenderAdapter(
            blender_bin="/fake/blender",
            addon_probe=lambda: True,
            runner=lambda *a, **kw: SimpleNamespace(returncode=0, stdout="", stderr=""),
        )
        with self.assertRaises(ProBlenderError):
            no_metrics.generate(HumanoidSpec(), out_dir)


class TestHumanoidUseCaseAndApi(unittest.TestCase):
    """Covers GenerateHumanoidUseCase, HTTP endpoints, error mapping, and static JS route."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.pro_output = self.root / "pro"
        self.free_output = self.root / "free"
        self.repo = FilesystemHumanoidRepository(self.pro_output)
        self.generator = _FakeHumanoidGenerator()
        self.uc = GenerateHumanoidUseCase(generator=self.generator, repository=self.repo)
        self.silent_logger = logging.getLogger("pro_studio.humanoid.test_silent")
        self.silent_logger.addHandler(logging.NullHandler())
        self.silent_logger.propagate = False
        self.app = FastAPI()
        self.app.include_router(create_humanoid_router(humanoid_uc=self.uc, logger=self.silent_logger))
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_options_returns_catalog_and_availability(self) -> None:
        response = self.client.get("/api/pro/humanoid/options")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["blender_available"])
        self.assertTrue(body["mpfb2_available"])
        rig_values = {item["value"] for item in body["rigs"]}
        self.assertTrue({"none", "game_engine", "mixamo", "default"}.issubset(rig_values))
        self.assertEqual(set(body["engines"]), {"universal_glb", "godot", "unity"})
        self.assertEqual(body["morphology"]["height_m"]["min"], 1.2)
        self.assertEqual(body["morphology"]["height_m"]["max"], 2.2)

    def test_generate_glb_and_optional_fbx(self) -> None:
        resp_glb = self.client.post(
            "/api/pro/humanoid/generate",
            json={
                "gender": 0.25,
                "age": 0.4,
                "muscle": 0.7,
                "weight": 0.45,
                "proportions": 0.55,
                "height_m": 1.88,
                "rig_type": "game_engine",
                "target_engine": "godot",
                "export_fbx": False,
            },
        )
        self.assertEqual(resp_glb.status_code, 200)
        glb_body = resp_glb.json()
        self.assertEqual(glb_body["verts"], 13380)
        self.assertEqual(glb_body["tris"], 26756)
        self.assertEqual(glb_body["bones"], 53)
        self.assertEqual(glb_body["height_m"], 1.88)
        self.assertEqual(glb_body["files"], ["humanoid.glb"])
        self.assertEqual(glb_body["warnings"], [])
        self.assertIsNone(glb_body["fbx_url"])
        self.assertEqual(glb_body["glb_url"], f"/pro-outputs/humanoids/{glb_body['asset_id']}/humanoid.glb")
        self.assertTrue((self.repo.root_dir / glb_body["asset_id"] / "humanoid.glb").is_file())

        warn_gen = _FakeHumanoidGenerator(warnings=("Non-glTF shader node detected.",))
        warn_uc = GenerateHumanoidUseCase(generator=warn_gen, repository=self.repo)
        warn_app = FastAPI()
        warn_app.include_router(create_humanoid_router(humanoid_uc=warn_uc, logger=self.silent_logger))
        warn_resp = TestClient(warn_app).post(
            "/api/pro/humanoid/generate",
            json={"rig_type": "mixamo", "target_engine": "godot"},
        )
        self.assertEqual(warn_resp.status_code, 200)
        self.assertEqual(warn_resp.json()["warnings"], ["Non-glTF shader node detected."])

        resp_fbx = self.client.post(
            "/api/pro/humanoid/generate",
            json={"rig_type": "none", "target_engine": "unity", "export_fbx": True},
        )
        self.assertEqual(resp_fbx.status_code, 200)
        fbx_body = resp_fbx.json()
        self.assertEqual(fbx_body["bones"], 0)
        self.assertEqual(fbx_body["files"], ["humanoid.glb", "humanoid.fbx"])
        self.assertEqual(fbx_body["fbx_url"], f"/pro-outputs/humanoids/{fbx_body['asset_id']}/humanoid.fbx")
        self.assertTrue((self.repo.root_dir / fbx_body["asset_id"] / "humanoid.fbx").is_file())

    def test_generate_validation_errors_400_and_422(self) -> None:
        resp_range = self.client.post("/api/pro/humanoid/generate", json={"height_m": 3.0})
        self.assertEqual(resp_range.status_code, 400)

        resp_rig = self.client.post("/api/pro/humanoid/generate", json={"rig_type": "bad_rig"})
        self.assertEqual(resp_rig.status_code, 400)

        resp_engine = self.client.post("/api/pro/humanoid/generate", json={"target_engine": "bad_engine"})
        self.assertEqual(resp_engine.status_code, 400)

        resp_type = self.client.post("/api/pro/humanoid/generate", json={"height_m": "tall"})
        self.assertEqual(resp_type.status_code, 422)

    def test_generate_error_mapping_and_cleanup(self) -> None:
        cases = (
            (ProEngineUnavailableError("mpfb2 missing"), 503),
            (ProBlenderError("blender crashed"), 500),
            (ProDomainError("domain error"), 500),
            (RuntimeError("secret stack trace"), 500),
        )
        for error, expected_status in cases:
            with self.subTest(error=type(error).__name__):
                before = set(self.repo.root_dir.iterdir())
                fake = _FakeHumanoidGenerator(error=error)
                uc = GenerateHumanoidUseCase(generator=fake, repository=self.repo)
                app = FastAPI()
                app.include_router(create_humanoid_router(humanoid_uc=uc, logger=self.silent_logger))
                resp = TestClient(app).post("/api/pro/humanoid/generate", json={})
                self.assertEqual(resp.status_code, expected_status)
                if isinstance(error, RuntimeError):
                    self.assertNotIn("secret stack trace", resp.json()["detail"])
                self.assertEqual(set(self.repo.root_dir.iterdir()), before)

    def test_use_case_rejects_invalid_command(self) -> None:
        with self.assertRaises(ProValidationError):
            self.uc.execute(GenerateHumanoidCommand(spec="bad"))  # type: ignore[arg-type]

    def test_mounted_app_serves_humanoid_js_and_keeps_501_placeholder(self) -> None:
        app = create_pro_app(
            pro_output_dir=self.pro_output,
            free_output_dir=self.free_output,
            log_path=self.root / "pro.log",
            gemini_client=_UnconfiguredGemini(),
        )
        client = TestClient(app)

        js_resp = client.get("/pro-static/humanoid.js")
        self.assertEqual(js_resp.status_code, 200)
        self.assertIn("javascript", js_resp.headers.get("content-type", "").lower())
        self.assertIn("/api/pro/humanoid/generate", js_resp.text)
        self.assertIn("SkeletonProfileHumanoid", js_resp.text)
        self.assertIn("mixamo", js_resp.text)

        opts_resp = client.get("/api/pro/humanoid/options")
        self.assertEqual(opts_resp.status_code, 200)

        legacy_501 = client.post("/api/pro/game-humanoid")
        self.assertEqual(legacy_501.status_code, 501)


if __name__ == "__main__":
    unittest.main()
