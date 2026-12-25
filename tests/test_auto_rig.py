"""CPU-only unit and API tests for B3 UniRig auto-rigging (`game_creature` extension)."""

from __future__ import annotations

import ast
import io
import json
import os
import stat
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.testclient import TestClient

from pro_studio.api.app_factory import create_pro_app
from pro_studio.api.auto_rig_routes import create_auto_rig_router
from pro_studio.application.auto_rig_dtos import AutoRigCommand
from pro_studio.application.use_cases.auto_rig_creature import (
    AutoRigCreatureUseCase,
    sanitize_mesh_filename,
)
from pro_studio.domain.auto_rig import (
    MAX_AUTO_RIG_UPLOAD_BYTES,
    AutoRigArtifacts,
    AutoRigAvailability,
    AutoRigBackend,
    AutoRigConfig,
    AutoRigRequest,
)
from pro_studio.domain.errors import (
    ProDomainError,
    ProEngineUnavailableError,
    ProValidationError,
)
from pro_studio.domain.game_presets import TargetEngine
from pro_studio.infrastructure.auto_rig_repository import FilesystemAutoRigRepository
from pro_studio.infrastructure.glb_rig_inspector import inspect_glb_rig
from pro_studio.infrastructure.unirig_adapter import UniRigSubprocessAdapter

_REPO_ROOT = Path(__file__).resolve().parent.parent
_FORBIDDEN_IMPORTS = {
    "hy3dgen",
    "hunyuan3d",
    "bpy",
    "trimesh",
    "torch",
    "blender",
}
_FORBIDDEN_PIPELINE_MODULES = ("humanoid", "pixel_art", "mpfb")


class _UnconfiguredGemini:
    is_configured = False


def _make_glb_bytes(
    *,
    joint_count: int = 18,
    include_skin: bool = True,
    include_joint_attrs: bool = True,
) -> bytes:
    """Build a minimal valid glTF 2.0 binary (.glb) payload for testing."""
    attrs: dict[str, int] = {"POSITION": 0}
    if include_joint_attrs:
        attrs["JOINTS_0"] = 1
        attrs["WEIGHTS_0"] = 2
    doc: dict[str, object] = {
        "asset": {"version": "2.0"},
        "meshes": [{"primitives": [{"attributes": attrs}]}],
    }
    if include_skin:
        doc["skins"] = [{"joints": list(range(joint_count))}]
    payload = json.dumps(doc).encode("utf-8")
    pad_len = (4 - (len(payload) % 4)) % 4
    payload += b" " * pad_len
    total_len = 12 + 8 + len(payload)
    header = struct.pack("<4sII", b"glTF", 2, total_len)
    chunk_header = struct.pack("<II", len(payload), 0x4E4F534A)
    return header + chunk_header + payload


def _create_fake_unirig_layout(root: Path) -> tuple[Path, Path]:
    """Create minimal UniRig repo scripts and an executable stub python path."""
    repo_dir = root / "UniRig"
    scripts_dir = repo_dir / "launch" / "inference"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    for name in ("generate_skeleton.sh", "generate_skin.sh", "merge.sh"):
        script = scripts_dir / name
        script.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        script.chmod(script.stat().st_mode | stat.S_IXUSR)

    py_bin = repo_dir / "venv" / "bin" / "python"
    py_bin.parent.mkdir(parents=True, exist_ok=True)
    py_bin.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    py_bin.chmod(py_bin.stat().st_mode | stat.S_IXUSR)
    return repo_dir, py_bin


class _FakeAutoRigPort:
    """In-memory AutoRigPort fake for use-case and FastAPI tests."""

    def __init__(
        self,
        *,
        available: bool = True,
        raise_error: Optional[Exception] = None,
        joint_count: int = 24,
    ) -> None:
        self.available = available
        self.raise_error = raise_error
        self.joint_count = joint_count
        self.calls: list[AutoRigRequest] = []

    def availability(self) -> AutoRigAvailability:
        if self.available:
            return AutoRigAvailability(
                available=True,
                repo_dir="/opt/UniRig",
                python_bin="/opt/UniRig/venv/bin/python",
                scripts_found=(
                    "launch/inference/generate_skeleton.sh",
                    "launch/inference/generate_skin.sh",
                    "launch/inference/merge.sh",
                ),
            )
        return AutoRigAvailability(
            available=False,
            missing_items=("repo_dir (/opt/UniRig)", "python_bin"),
            warning="UniRig venv missing.",
        )

    def rig(self, request: AutoRigRequest) -> AutoRigArtifacts:
        self.calls.append(request)
        if self.raise_error is not None:
            raise self.raise_error
        request.output_glb_path.write_bytes(_make_glb_bytes(joint_count=self.joint_count))
        skeleton_path = None
        skin_path = None
        if request.config.keep_intermediates:
            skeleton_path = request.output_glb_path.parent / "creature_skeleton.fbx"
            skin_path = request.output_glb_path.parent / "creature_skin.fbx"
            skeleton_path.write_bytes(b"FAKE-SKEL-FBX")
            skin_path.write_bytes(b"FAKE-SKIN-FBX")
        return AutoRigArtifacts(
            rigged_glb_path=request.output_glb_path,
            joint_count=self.joint_count,
            skin_count=1,
            target_engine=request.config.target_engine,
            backend_used="unirig:subprocess",
            skeleton_fbx_path=skeleton_path,
            skin_fbx_path=skin_path,
            warnings=("UniRig exports deform bones only (no IK/control rig).",),
        )


class TestAutoRigIsolation(unittest.TestCase):
    """Verifies B3 stays isolated from 3D libs, torch, `game_humanoid`, and `pixel_art`."""

    def test_no_forbidden_imports_or_cross_pipeline_coupling(self) -> None:
        files = [
            _REPO_ROOT / "pro_studio" / "domain" / "auto_rig.py",
            _REPO_ROOT / "pro_studio" / "domain" / "auto_rig_ports.py",
            _REPO_ROOT / "pro_studio" / "application" / "auto_rig_dtos.py",
            _REPO_ROOT / "pro_studio" / "application" / "use_cases" / "auto_rig_creature.py",
            _REPO_ROOT / "pro_studio" / "infrastructure" / "glb_rig_inspector.py",
            _REPO_ROOT / "pro_studio" / "infrastructure" / "auto_rig_repository.py",
            _REPO_ROOT / "pro_studio" / "infrastructure" / "unirig_adapter.py",
            _REPO_ROOT / "pro_studio" / "api" / "auto_rig_schemas.py",
            _REPO_ROOT / "pro_studio" / "api" / "auto_rig_routes.py",
        ]
        for file_path in files:
            tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        root = alias.name.split(".", 1)[0].lower()
                        self.assertNotIn(root, _FORBIDDEN_IMPORTS, f"Forbidden import {alias.name} in {file_path}")
                        for forbidden in _FORBIDDEN_PIPELINE_MODULES:
                            self.assertNotIn(forbidden, alias.name.lower(), f"Cross-pipeline import in {file_path}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    root = node.module.split(".", 1)[0].lower()
                    self.assertNotIn(root, _FORBIDDEN_IMPORTS, f"Forbidden import {node.module} in {file_path}")
                    for forbidden in _FORBIDDEN_PIPELINE_MODULES:
                        self.assertNotIn(forbidden, node.module.lower(), f"Cross-pipeline import in {file_path}")


class TestAutoRigDomainAndInspector(unittest.TestCase):
    """Validates frozen VOs and stdlib GLB rig inspection."""

    def test_config_validation(self) -> None:
        cfg = AutoRigConfig(target_engine=TargetEngine.GODOT, seed=7, keep_intermediates=True)
        self.assertEqual(cfg.backend, AutoRigBackend.UNIRIG)
        with self.assertRaises(ProValidationError):
            AutoRigConfig(seed=True)  # type: ignore[arg-type]
        with self.assertRaises(ProValidationError):
            AutoRigConfig(seed=-1)
        with self.assertRaises(ProValidationError):
            AutoRigConfig(timeout_seconds=5)
        with self.assertRaises(ProValidationError):
            AutoRigConfig(target_engine="godot")  # type: ignore[arg-type]
        with self.assertRaises(ProValidationError):
            AutoRigBackend.parse("mixamo")

    def test_request_and_filename_validation(self) -> None:
        self.assertEqual(sanitize_mesh_filename("../../dragon.GLB"), ("input.glb", "dragon"))
        self.assertEqual(sanitize_mesh_filename("my wolf!.obj"), ("input.obj", "my_wolf"))
        with self.assertRaises(ProValidationError):
            sanitize_mesh_filename("notes.txt")
        with self.assertRaises(ProValidationError):
            sanitize_mesh_filename("")
        with self.assertRaises(ProValidationError):
            AutoRigRequest(
                input_mesh_path=Path("/tmp/a.txt"),
                output_glb_path=Path("/tmp/out.glb"),
                work_dir=Path("/tmp/work"),
            )
        with self.assertRaises(ProValidationError):
            AutoRigRequest(
                input_mesh_path=Path("/tmp/a.glb"),
                output_glb_path=Path("/tmp/out.fbx"),
                work_dir=Path("/tmp/work"),
            )

    def test_glb_inspector_cases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            rigged = tmp_path / "rigged.glb"
            rigged.write_bytes(_make_glb_bytes(joint_count=31, include_skin=True, include_joint_attrs=True))
            summary = inspect_glb_rig(rigged)
            self.assertEqual(summary.skin_count, 1)
            self.assertEqual(summary.joint_count, 31)
            self.assertTrue(summary.has_joint_attributes)
            self.assertEqual(summary.warnings, ())

            no_attrs = tmp_path / "no_attrs.glb"
            no_attrs.write_bytes(_make_glb_bytes(joint_count=10, include_skin=True, include_joint_attrs=False))
            warn_summary = inspect_glb_rig(no_attrs)
            self.assertEqual(warn_summary.skin_count, 1)
            self.assertFalse(warn_summary.has_joint_attributes)
            self.assertTrue(warn_summary.warnings)

            unrigged = tmp_path / "unrigged.glb"
            unrigged.write_bytes(_make_glb_bytes(include_skin=False, include_joint_attrs=False))
            self.assertEqual(inspect_glb_rig(unrigged).skin_count, 0)

            bad = tmp_path / "bad.glb"
            bad.write_bytes(b"NOT_A_GLB_FILE_AT_ALL")
            with self.assertRaises(ProDomainError):
                inspect_glb_rig(bad)


class TestUniRigSubprocessAdapter(unittest.TestCase):
    """Tests the 3-stage sequential subprocess lifecycle without GPU or UniRig installed."""

    def test_availability_missing_vs_ready(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing_adapter = UniRigSubprocessAdapter(
                repo_dir=root / "absent",
                python_bin=root / "absent" / "venv" / "bin" / "python",
            )
            snap = missing_adapter.availability()
            self.assertFalse(snap.available)
            self.assertTrue(snap.missing_items)
            self.assertIsNotNone(snap.warning)

            repo_dir, py_bin = _create_fake_unirig_layout(root)
            ready_adapter = UniRigSubprocessAdapter(repo_dir=repo_dir, python_bin=py_bin)
            ready_snap = ready_adapter.availability()
            self.assertTrue(ready_snap.available)
            self.assertEqual(len(ready_snap.scripts_found), 3)
            self.assertEqual(ready_snap.missing_items, ())

    def test_three_stage_pipeline_cleans_intermediates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_dir, py_bin = _create_fake_unirig_layout(root)
            input_mesh = root / "dragon.glb"
            input_mesh.write_bytes(_make_glb_bytes(include_skin=False))
            work_dir = root / "job" / "work"
            output_glb = root / "job" / "dragon_rigged.glb"

            calls: list[tuple[list[str], dict[str, object]]] = []

            def fake_runner(argv, **kwargs):
                calls.append((list(argv), dict(kwargs)))
                self.assertNotIn("shell", kwargs)
                out_path = Path(argv[argv.index("--output") + 1])
                out_path.parent.mkdir(parents=True, exist_ok=True)
                if out_path.suffix == ".glb":
                    out_path.write_bytes(_make_glb_bytes(joint_count=22))
                else:
                    out_path.write_bytes(b"FBX-DATA")
                return subprocess.CompletedProcess(argv, 0, stdout="ok", stderr="")

            adapter = UniRigSubprocessAdapter(
                repo_dir=repo_dir,
                python_bin=py_bin,
                runner=fake_runner,
            )
            req = AutoRigRequest(
                input_mesh_path=input_mesh,
                output_glb_path=output_glb,
                work_dir=work_dir,
                config=AutoRigConfig(target_engine=TargetEngine.GODOT, seed=99, keep_intermediates=False),
            )
            artifacts = adapter.rig(req)

            self.assertEqual(len(calls), 3)
            self.assertTrue(calls[0][0][1].endswith("generate_skeleton.sh"))
            self.assertTrue(calls[1][0][1].endswith("generate_skin.sh"))
            self.assertTrue(calls[2][0][1].endswith("merge.sh"))
            # Merge must consume the skin FBX output, never raw skeleton FBX.
            skin_out = calls[1][0][calls[1][0].index("--output") + 1]
            merge_src = calls[2][0][calls[2][0].index("--source") + 1]
            self.assertEqual(merge_src, skin_out)

            # Isolated venv PATH + bytecode/user-site guards.
            env = calls[0][1]["env"]
            assert isinstance(env, dict)
            self.assertTrue(env["PATH"].startswith(str(py_bin.parent) + os.pathsep))
            self.assertEqual(env["PYTHONDONTWRITEBYTECODE"], "1")
            self.assertEqual(env["PYTHONNOUSERSITE"], "1")

            self.assertEqual(artifacts.joint_count, 22)
            self.assertEqual(artifacts.skin_count, 1)
            self.assertEqual(artifacts.target_engine, TargetEngine.GODOT)
            self.assertIsNone(artifacts.skeleton_fbx_path)
            self.assertIsNone(artifacts.skin_fbx_path)
            self.assertTrue(output_glb.is_file())
            self.assertFalse(work_dir.exists())

    def test_keep_intermediates_persists_fbx_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_dir, py_bin = _create_fake_unirig_layout(root)
            input_mesh = root / "wolf.glb"
            input_mesh.write_bytes(_make_glb_bytes(include_skin=False))
            output_glb = root / "job" / "wolf_rigged.glb"

            def fake_runner(argv, **kwargs):
                out_path = Path(argv[argv.index("--output") + 1])
                out_path.parent.mkdir(parents=True, exist_ok=True)
                if out_path.suffix == ".glb":
                    out_path.write_bytes(_make_glb_bytes(joint_count=19))
                else:
                    out_path.write_bytes(b"FBX-DATA")
                return subprocess.CompletedProcess(argv, 0, stdout="ok", stderr="")

            adapter = UniRigSubprocessAdapter(repo_dir=repo_dir, python_bin=py_bin, runner=fake_runner)
            artifacts = adapter.rig(
                AutoRigRequest(
                    input_mesh_path=input_mesh,
                    output_glb_path=output_glb,
                    work_dir=root / "job" / "work",
                    config=AutoRigConfig(keep_intermediates=True),
                )
            )
            self.assertIsNotNone(artifacts.skeleton_fbx_path)
            self.assertIsNotNone(artifacts.skin_fbx_path)
            self.assertTrue(artifacts.skeleton_fbx_path.is_file())
            self.assertTrue(artifacts.skin_fbx_path.is_file())

    def test_stage_failures_timeout_and_unskinned_merge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_dir, py_bin = _create_fake_unirig_layout(root)
            input_mesh = root / "slime.glb"
            input_mesh.write_bytes(_make_glb_bytes(include_skin=False))
            output_glb = root / "job" / "slime_rigged.glb"
            req = AutoRigRequest(
                input_mesh_path=input_mesh,
                output_glb_path=output_glb,
                work_dir=root / "job" / "work",
            )

            # 1) Non-zero exit code on skeleton stage
            fail_adapter = UniRigSubprocessAdapter(
                repo_dir=repo_dir,
                python_bin=py_bin,
                runner=lambda argv, **kw: subprocess.CompletedProcess(argv, 1, stdout="", stderr="CUDA OOM"),
            )
            with self.assertRaises(ProDomainError) as ctx:
                fail_adapter.rig(req)
            self.assertIn("CUDA OOM", str(ctx.exception))

            # 2) Timeout on skin stage
            def timeout_runner(argv, **kwargs):
                if argv[1].endswith("generate_skeleton.sh"):
                    Path(argv[argv.index("--output") + 1]).write_bytes(b"SKEL")
                    return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
                raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

            timeout_adapter = UniRigSubprocessAdapter(repo_dir=repo_dir, python_bin=py_bin, runner=timeout_runner)
            with self.assertRaises(ProDomainError) as ctx:
                timeout_adapter.rig(req)
            self.assertIn("timed out", str(ctx.exception))

            # 3) Merge emits an unskinned GLB (0 skins) -> must fail and remove output.
            def unskinned_runner(argv, **kwargs):
                out_path = Path(argv[argv.index("--output") + 1])
                out_path.parent.mkdir(parents=True, exist_ok=True)
                if out_path.suffix == ".glb":
                    out_path.write_bytes(_make_glb_bytes(include_skin=False))
                else:
                    out_path.write_bytes(b"FBX")
                return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

            unskinned_adapter = UniRigSubprocessAdapter(repo_dir=repo_dir, python_bin=py_bin, runner=unskinned_runner)
            with self.assertRaises(ProDomainError) as ctx:
                unskinned_adapter.rig(req)
            self.assertIn("valid skin", str(ctx.exception))
            self.assertFalse(output_glb.exists())

            # 4) Unavailable runtime raises ProEngineUnavailableError.
            missing_adapter = UniRigSubprocessAdapter(repo_dir=root / "nope", python_bin=root / "nope/py")
            with self.assertRaises(ProEngineUnavailableError):
                missing_adapter.rig(req)


class TestAutoRigRepositoryAndApi(unittest.TestCase):
    """Covers UUID traversal guards, use case orchestration, and FastAPI routes."""

    def test_repository_traversal_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = FilesystemAutoRigRepository(Path(tmp))
            job_id = repo.allocate_job_id()
            saved = repo.save_input_mesh(job_id, "input.glb", b"DATA")
            self.assertTrue(saved.is_file())
            self.assertEqual(repo.public_url(job_id, "dragon_rigged.glb"), f"/pro-outputs/auto-rig/{job_id}/dragon_rigged.glb")
            with self.assertRaises(ProValidationError):
                repo.public_url("../evil", "dragon_rigged.glb")
            with self.assertRaises(ProValidationError):
                repo.public_url(job_id, "../evil.glb")
            with self.assertRaises(ProValidationError):
                repo.public_url(job_id, "bad.exe")

    def test_api_endpoints_and_error_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = FilesystemAutoRigRepository(Path(tmp))
            fake_port = _FakeAutoRigPort(available=True, joint_count=27)
            uc = AutoRigCreatureUseCase(auto_rig=fake_port, repository=repo)
            app = FastAPI()
            app.include_router(create_auto_rig_router(auto_rig_uc=uc))
            client = TestClient(app)

            # Options endpoint
            opt_resp = client.get("/api/pro/auto-rig/options")
            self.assertEqual(opt_resp.status_code, 200)
            opts = opt_resp.json()
            self.assertTrue(opts["available"])
            self.assertEqual(opts["default_engine"], "universal_glb")
            self.assertEqual([e["id"] for e in opts["engines"]], ["universal_glb", "godot", "unity", "unreal"])

            # Happy path with intermediates
            mesh_bytes = _make_glb_bytes(include_skin=False)
            resp = client.post(
                "/api/pro/auto-rig",
                files={"mesh": ("dragon.glb", io.BytesIO(mesh_bytes), "model/gltf-binary")},
                data={"target_engine": "godot", "seed": "12", "keep_intermediates": "true"},
            )
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertEqual(body["joint_count"], 27)
            self.assertEqual(body["skin_count"], 1)
            self.assertEqual(body["target_engine"], "godot")
            self.assertTrue(body["glb_url"].startswith("/pro-outputs/auto-rig/"))
            self.assertIsNotNone(body["skeleton_fbx_url"])
            self.assertIsNotNone(body["skin_fbx_url"])

            # Validation errors (400 / 422)
            bad_ext = client.post(
                "/api/pro/auto-rig",
                files={"mesh": ("notes.txt", io.BytesIO(b"hello"), "text/plain")},
            )
            self.assertEqual(bad_ext.status_code, 400)
            empty_resp = client.post(
                "/api/pro/auto-rig",
                files={"mesh": ("empty.glb", io.BytesIO(b""), "model/gltf-binary")},
            )
            self.assertEqual(empty_resp.status_code, 400)
            missing_file = client.post("/api/pro/auto-rig")
            self.assertEqual(missing_file.status_code, 422)

            # Unavailable runtime -> 503
            fake_port.available = False
            unavail = client.post(
                "/api/pro/auto-rig",
                files={"mesh": ("dragon.glb", io.BytesIO(mesh_bytes), "model/gltf-binary")},
            )
            self.assertEqual(unavail.status_code, 503)

            # Adapter failure -> 500
            fake_port.available = True
            fake_port.raise_error = ProDomainError("Stage failed")
            err = client.post(
                "/api/pro/auto-rig",
                files={"mesh": ("dragon.glb", io.BytesIO(mesh_bytes), "model/gltf-binary")},
            )
            self.assertEqual(err.status_code, 500)

    def test_oversized_upload_rejected_before_adapter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = FilesystemAutoRigRepository(Path(tmp))
            fake_port = _FakeAutoRigPort(available=True)
            uc = AutoRigCreatureUseCase(auto_rig=fake_port, repository=repo)
            with self.assertRaises(ProValidationError):
                uc.execute(
                    AutoRigCommand(
                        input_bytes=b"x" * (MAX_AUTO_RIG_UPLOAD_BYTES + 1),
                        source_filename="huge.glb",
                    )
                )
            self.assertEqual(fake_port.calls, [])

    def test_mounted_in_create_pro_app_and_static_js_served(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app = create_pro_app(
                pro_output_dir=base / "pro",
                free_output_dir=base / "free",
                log_path=base / "pro.log",
                gemini_client=_UnconfiguredGemini(),
            )
            client = TestClient(app)

            opt_resp = client.get("/api/pro/auto-rig/options")
            self.assertEqual(opt_resp.status_code, 200)
            self.assertIn("availability", opt_resp.json())

            js_resp = client.get("/pro-static/auto_rig.js")
            self.assertEqual(js_resp.status_code, 200)
            self.assertIn("auto-rig", js_resp.text)

            html_resp = client.get("/")
            self.assertEqual(html_resp.status_code, 200)
            self.assertIn("tab-auto_rig", html_resp.text)
            self.assertIn("/pro-static/auto_rig.js", html_resp.text)


if __name__ == "__main__":
    unittest.main()
