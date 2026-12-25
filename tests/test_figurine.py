"""CPU-only unit and API tests for B3 Phase 1 Print-Ready Figurine pipeline (no Blender execution)."""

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
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from pro_studio.api.app_factory import create_pro_app
from pro_studio.api.figurine_routes import create_figurine_router
from pro_studio.application.figurine_dtos import PrepareFigurineCommand
from pro_studio.application.use_cases.build_figurine_prompt import BuildFigurinePromptUseCase
from pro_studio.application.use_cases.prepare_figurine import (
    PrepareFigurineUseCase,
    validate_figurine_upload_filename,
)
from pro_studio.domain.errors import (
    ProBlenderError,
    ProDomainError,
    ProEngineUnavailableError,
    ProValidationError,
)
from pro_studio.domain.figurine import (
    EXTRA_NOTES_MAX_LEN,
    PRINTER_PROFILE_DEFAULTS,
    FigurineBaseMode,
    FigurineDimensionsMm,
    FigurineMetrics,
    FigurinePoseMode,
    FigurinePrintConfig,
    FigurinePromptConfig,
    FigurineStyle,
    FigurineSubjectScope,
    FigurineViewMode,
    PrinterProfile,
    build_reference_checklist,
    build_reference_prompt,
)
from pro_studio.infrastructure.figurine_blender_adapter import (
    FigurineBlenderAdapter,
    resolve_figurine_timeout_s,
)
from pro_studio.infrastructure.figurine_repository import FilesystemFigurineRepository

_REPO_ROOT = Path(__file__).resolve().parent.parent
_FORBIDDEN_IMPORTS = {"bpy", "torch", "hy3dgen", "hunyuan3d", "trimesh"}


class _UnconfiguredGemini:
    is_configured = False


class _FakeFigurineProcessor:
    """Fake FigurineProcessorPort that never spawns Blender."""

    def __init__(
        self,
        *,
        available: bool = True,
        reason: str | None = None,
        error: Exception | None = None,
        warnings: tuple[str, ...] = (),
        relief_applied: bool = False,
        is_manifold: bool = True,
        non_manifold_edges: int = 0,
    ) -> None:
        self._available = available
        self._reason = reason
        self._error = error
        self._warnings = warnings
        self._relief_applied = relief_applied
        self._is_manifold = is_manifold
        self._non_manifold_edges = non_manifold_edges
        self.calls: list[tuple[Path, FigurinePrintConfig, Path]] = []

    def availability(self) -> dict[str, Any]:
        return {
            "blender_available": self._available,
            "reason": self._reason,
        }

    def process(
        self,
        input_mesh: Path,
        config: FigurinePrintConfig,
        out_dir: Path,
    ) -> FigurineMetrics:
        self.calls.append((input_mesh, config, out_dir))
        if self._error is not None:
            raise self._error
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "figurine.stl").write_bytes(b"solid figurine\nendsolid figurine\n")
        files = ["figurine.stl"]
        if config.add_base and config.base_mode is FigurineBaseMode.SEPARATE:
            (out_dir / "base.stl").write_bytes(b"solid base\nendsolid base\n")
            files.append("base.stl")
        (out_dir / "figurine.glb").write_bytes(b"glTF-fake-preview")
        files.append("figurine.glb")

        warnings = list(self._warnings)
        if config.export_3mf:
            warnings.append("3MF export unavailable; exported STL instead.")

        height = float(config.target_height_mm or 120.0)
        return FigurineMetrics(
            is_manifold=self._is_manifold,
            non_manifold_edges=self._non_manifold_edges,
            verts=24000,
            tris=48000,
            dimensions_mm=FigurineDimensionsMm(x=46.5, y=38.2, z=height),
            volume_cm3=72.45,
            files=tuple(files),
            warnings=tuple(warnings),
            relief_applied=self._relief_applied,
        )


def _assert_no_forbidden_imports(testcase: unittest.TestCase, paths: list[Path]) -> None:
    for file_path in paths:
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".", 1)[0].lower()
                    testcase.assertNotIn(
                        root,
                        _FORBIDDEN_IMPORTS,
                        f"Forbidden import '{alias.name}' in {file_path}",
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".", 1)[0].lower()
                testcase.assertNotIn(
                    root,
                    _FORBIDDEN_IMPORTS,
                    f"Forbidden import '{node.module}' in {file_path}",
                )


class TestFigurineIsolation(unittest.TestCase):
    """Ensures zero bpy/torch/hy3dgen/trimesh imports outside the Blender worker."""

    def test_ast_isolation(self) -> None:
        files = [
            _REPO_ROOT / "pro_studio" / "domain" / "figurine.py",
            _REPO_ROOT / "pro_studio" / "domain" / "figurine_ports.py",
            _REPO_ROOT / "pro_studio" / "application" / "figurine_dtos.py",
            _REPO_ROOT / "pro_studio" / "application" / "use_cases" / "build_figurine_prompt.py",
            _REPO_ROOT / "pro_studio" / "application" / "use_cases" / "prepare_figurine.py",
            _REPO_ROOT / "pro_studio" / "api" / "figurine_schemas.py",
            _REPO_ROOT / "pro_studio" / "api" / "figurine_routes.py",
            _REPO_ROOT / "pro_studio" / "infrastructure" / "figurine_blender_adapter.py",
            _REPO_ROOT / "pro_studio" / "infrastructure" / "figurine_repository.py",
            _REPO_ROOT / "tests" / "test_figurine.py",
        ]
        _assert_no_forbidden_imports(self, files)


class TestFigurineDomain(unittest.TestCase):
    """Direct validation tests for figurine VOs, metrics, and deterministic prompt builder."""

    def test_enum_parsing_and_rejections(self) -> None:
        self.assertEqual(FigurineViewMode.parse(" TURNAROUND_2X2 "), FigurineViewMode.TURNAROUND_2X2)
        self.assertEqual(FigurineViewMode.parse("single_front"), FigurineViewMode.SINGLE_FRONT)
        self.assertEqual(FigurineStyle.parse("resin_1_7"), FigurineStyle.RESIN_1_7)
        self.assertEqual(FigurineStyle.parse("ANIMATED_3D"), FigurineStyle.ANIMATED_3D)
        self.assertEqual(FigurineSubjectScope.parse("isolate_left"), FigurineSubjectScope.ISOLATE_LEFT)
        self.assertEqual(FigurineSubjectScope.parse("merged_group"), FigurineSubjectScope.MERGED_GROUP)
        self.assertEqual(
            FigurinePoseMode.parse("compact_print_friendly"),
            FigurinePoseMode.COMPACT_PRINT_FRIENDLY,
        )
        self.assertEqual(PrinterProfile.parse(" SLA_RESIN "), PrinterProfile.SLA_RESIN)
        self.assertEqual(PrinterProfile.parse("fdm_filament"), PrinterProfile.FDM_FILAMENT)
        self.assertEqual(FigurineBaseMode.parse("separate"), FigurineBaseMode.SEPARATE)

        for parser, bad_values in (
            (FigurineViewMode.parse, ("3x3_grid", 123, None)),
            (FigurineStyle.parse, ("chibi_clay", True)),
            (FigurineSubjectScope.parse, ("center_only", 0)),
            (FigurinePoseMode.parse, ("t_pose", [])),
            (PrinterProfile.parse, ("sls_nylon", 42)),
            (FigurineBaseMode.parse, ("floating", False)),
        ):
            for bad in bad_values:
                with self.subTest(parser=parser.__qualname__, bad=bad):
                    with self.assertRaises(ProValidationError):
                        parser(bad)

    def test_prompt_config_sanitization_and_limits(self) -> None:
        cfg = FigurinePromptConfig(extra_notes="  glasses\x00 and \n\t leather   jacket  ")
        self.assertEqual(cfg.extra_notes, "glasses and leather jacket")
        self.assertEqual(cfg.view_mode, FigurineViewMode.TURNAROUND_2X2)
        self.assertTrue(cfg.complete_cropped_lower)

        exact_limit = FigurinePromptConfig(extra_notes="a" * EXTRA_NOTES_MAX_LEN)
        self.assertEqual(len(exact_limit.extra_notes), EXTRA_NOTES_MAX_LEN)

        with self.assertRaises(ProValidationError):
            FigurinePromptConfig(extra_notes="a" * (EXTRA_NOTES_MAX_LEN + 1))
        with self.assertRaises(ProValidationError):
            FigurinePromptConfig(extra_notes=123)  # type: ignore[arg-type]
        with self.assertRaises(ProValidationError):
            FigurinePromptConfig(complete_cropped_lower="yes")  # type: ignore[arg-type]

    def test_print_config_profile_defaults_and_boundaries(self) -> None:
        sla = FigurinePrintConfig(printer_profile="sla_resin")
        self.assertEqual(sla.target_height_mm, PRINTER_PROFILE_DEFAULTS[PrinterProfile.SLA_RESIN].target_height_mm)
        self.assertEqual(sla.target_height_mm, 120.0)
        self.assertEqual(sla.relief_strength, 0.35)
        self.assertEqual(sla.base_thickness_mm, 3.5)
        self.assertIsNone(sla.base_diameter_mm)
        self.assertEqual(sla.to_worker_config()["printer_profile"], "sla_resin")

        fdm = FigurinePrintConfig(printer_profile="fdm_filament")
        self.assertEqual(fdm.target_height_mm, 160.0)
        self.assertEqual(fdm.relief_strength, 0.45)
        self.assertEqual(fdm.base_thickness_mm, 5.0)
        self.assertEqual(fdm.profile_defaults.smooth_iterations, 4)

        low = FigurinePrintConfig(
            target_height_mm=50.0,
            relief_strength=0.0,
            add_base=True,
            base_mode="separate",
            base_diameter_mm=20.0,
            base_thickness_mm=1.5,
            export_3mf=True,
        )
        high = FigurinePrintConfig(
            target_height_mm=300.0,
            relief_strength=1.0,
            add_base=False,
            base_mode="merged",
            base_diameter_mm=320.0,
            base_thickness_mm=25.0,
        )
        self.assertEqual(low.target_height_mm, 50.0)
        self.assertEqual(high.target_height_mm, 300.0)

        invalid_cases: tuple[dict[str, Any], ...] = (
            {"target_height_mm": 49.9},
            {"target_height_mm": 300.1},
            {"target_height_mm": math.nan},
            {"target_height_mm": math.inf},
            {"target_height_mm": True},
            {"target_height_mm": "120"},
            {"relief_strength": -0.01},
            {"relief_strength": 1.01},
            {"relief_strength": False},
            {"base_diameter_mm": 19.9},
            {"base_diameter_mm": 320.1},
            {"base_thickness_mm": 1.49},
            {"base_thickness_mm": 25.1},
            {"add_base": "true"},
            {"export_3mf": 1},
            {"printer_profile": "unknown"},
            {"base_mode": "glued"},
        )
        for kwargs in invalid_cases:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ProValidationError):
                    FigurinePrintConfig(**kwargs)

    def test_metrics_validation(self) -> None:
        valid = FigurineMetrics.from_dict(
            {
                "is_manifold": True,
                "non_manifold_edges": 0,
                "verts": 12000,
                "tris": 24000,
                "dimensions_mm": {"x": 45.0, "y": 35.0, "z": 120.0},
                "volume_cm3": 68.5,
                "files": ["figurine.stl", "figurine.glb", "figurine.stl"],
                "warnings": ["  skipped texture relief  ", ""],
                "relief_applied": False,
            }
        )
        self.assertEqual(valid.files, ("figurine.stl", "figurine.glb"))
        self.assertEqual(valid.warnings, ("skipped texture relief",))
        self.assertEqual(valid.to_dict()["dimensions_mm"], {"x": 45.0, "y": 35.0, "z": 120.0})

        bad_payloads: tuple[Any, ...] = (
            "not-a-dict",
            {"is_manifold": True},
            {
                "is_manifold": True,
                "non_manifold_edges": 3,
                "verts": 100,
                "tris": 200,
                "dimensions_mm": {"x": 10.0, "y": 10.0, "z": 100.0},
                "volume_cm3": 10.0,
                "files": ["figurine.stl"],
            },
            {
                "is_manifold": True,
                "non_manifold_edges": 0,
                "verts": -1,
                "tris": 200,
                "dimensions_mm": {"x": 10.0, "y": 10.0, "z": 100.0},
                "volume_cm3": 10.0,
                "files": ["figurine.stl"],
            },
            {
                "is_manifold": True,
                "non_manifold_edges": 0,
                "verts": 100,
                "tris": 200,
                "dimensions_mm": {"x": -1.0, "y": 10.0, "z": 100.0},
                "volume_cm3": 10.0,
                "files": ["figurine.stl"],
            },
            {
                "is_manifold": True,
                "non_manifold_edges": 0,
                "verts": 100,
                "tris": 200,
                "dimensions_mm": {"x": 10.0, "y": 10.0, "z": 100.0},
                "volume_cm3": 10.0,
                "files": ["figurine.glb"],
            },
            {
                "is_manifold": True,
                "non_manifold_edges": 0,
                "verts": 100,
                "tris": 200,
                "dimensions_mm": {"x": 10.0, "y": 10.0, "z": 100.0},
                "volume_cm3": 10.0,
                "files": ["../evil.stl"],
            },
            {
                "is_manifold": True,
                "non_manifold_edges": 0,
                "verts": 100,
                "tris": 200,
                "dimensions_mm": {"x": 10.0, "y": 10.0, "z": 100.0},
                "volume_cm3": 10.0,
                "files": ["figurine.stl"],
                "warnings": "not-a-list",
            },
            {
                "is_manifold": True,
                "non_manifold_edges": 0,
                "verts": 100,
                "tris": 200,
                "dimensions_mm": {"x": 10.0, "y": 10.0, "z": 100.0},
                "volume_cm3": 10.0,
                "files": ["figurine.stl"],
                "relief_applied": "yes",
            },
        )
        for bad in bad_payloads:
            with self.subTest(bad=bad):
                with self.assertRaises(ProValidationError):
                    FigurineMetrics.from_dict(bad)

    def test_build_reference_prompt_rules(self) -> None:
        turnaround_cfg = FigurinePromptConfig(
            view_mode=FigurineViewMode.TURNAROUND_2X2,
            style=FigurineStyle.RESIN_1_7,
            subject_scope=FigurineSubjectScope.SINGLE_SUBJECT,
            pose_mode=FigurinePoseMode.COMPACT_PRINT_FRIENDLY,
            complete_cropped_lower=True,
            extra_notes="wearing round glasses",
        )
        prompt_2x2 = build_reference_prompt(turnaround_cfg)
        self.assertIn("#808080", prompt_2x2)
        self.assertIn("2x2 orthographic turnaround", prompt_2x2)
        self.assertIn("90-degree left profile", prompt_2x2)
        self.assertIn("90-degree right profile", prompt_2x2)
        self.assertIn("85%", prompt_2x2)
        self.assertIn("locked horizontal alignments", prompt_2x2)
        self.assertIn("never chibi", prompt_2x2)
        self.assertIn("solid cohesive hair volumes", prompt_2x2)
        self.assertIn("compact, print-friendly standing pose", prompt_2x2)
        self.assertIn("close to the torso or resting naturally in pockets", prompt_2x2)
        self.assertIn("Naturally complete any cropped legs", prompt_2x2)
        self.assertIn("Additional details: wearing round glasses.", prompt_2x2)

        checklist_2x2 = build_reference_checklist(turnaround_cfg)
        self.assertTrue(any("4 orthographic views" in item for item in checklist_2x2))
        self.assertTrue(any("#808080" in item for item in checklist_2x2))

        front_cfg = FigurinePromptConfig(
            view_mode=FigurineViewMode.SINGLE_FRONT,
            style=FigurineStyle.ANIMATED_3D,
            subject_scope=FigurineSubjectScope.ISOLATE_LEFT,
            pose_mode=FigurinePoseMode.KEEP_REFERENCE_POSE,
            complete_cropped_lower=False,
        )
        prompt_front = build_reference_prompt(front_cfg)
        self.assertIn("#808080", prompt_front)
        self.assertIn("single full-body orthographic front view", prompt_front)
        self.assertNotIn("2x2 orthographic turnaround", prompt_front)
        self.assertIn("Isolate ONLY the subject on the left side", prompt_front)
        self.assertIn("3D animated film character figurine sculpt", prompt_front)
        self.assertIn("Preserve the natural pose and gesture", prompt_front)
        self.assertIn("Preserve the visible lower-body framing", prompt_front)
        self.assertNotIn("Additional details:", prompt_front)

        checklist_front = build_reference_checklist(front_cfg)
        self.assertTrue(any("single full-body orthographic front view" in item for item in checklist_front))

        prompt_right = build_reference_prompt(
            FigurinePromptConfig(subject_scope=FigurineSubjectScope.ISOLATE_RIGHT)
        )
        self.assertIn("Isolate ONLY the subject on the right side", prompt_right)

        prompt_merged = build_reference_prompt(
            FigurinePromptConfig(subject_scope=FigurineSubjectScope.MERGED_GROUP)
        )
        self.assertIn("fused into one continuous, solid, single-piece 3D-printable volume", prompt_merged)

        with self.assertRaises(ProValidationError):
            build_reference_prompt("not-a-config")  # type: ignore[arg-type]
        with self.assertRaises(ProValidationError):
            build_reference_checklist("not-a-config")  # type: ignore[arg-type]


class TestFigurineRepositoryAndAdapter(unittest.TestCase):
    """Covers UUID anti-traversal guards and FigurineBlenderAdapter subprocess error handling."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.repo = FilesystemFigurineRepository(self.root / "pro")
        self.dummy_script = self.root / "fake_worker.py"
        self.dummy_script.write_text("# fake worker\n", encoding="utf-8")
        self.dummy_glb = self.root / "sample.glb"
        self.dummy_glb.write_bytes(b"glTF-input-bytes")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_repository_uuid_and_path_traversal_guards(self) -> None:
        uid = self.repo.allocate_job_id()
        job_dir = self.repo.prepare_job_dir(uid)
        self.assertEqual(job_dir.parent, self.repo.root_dir)

        saved_glb = self.repo.save_input_mesh(uid, "hero.glb", b"glb-bytes")
        self.assertEqual(saved_glb.name, "input.glb")
        self.assertEqual(saved_glb.parent, job_dir)

        saved_obj = self.repo.save_input_mesh(uid, "hero.OBJ", b"v 0 0 0\n")
        self.assertEqual(saved_obj.name, "input.obj")

        self.assertEqual(
            self.repo.public_url(uid, "figurine.stl"),
            f"/pro-outputs/figurines/{uid}/figurine.stl",
        )
        self.assertEqual(
            self.repo.public_url(uid, "base.stl"),
            f"/pro-outputs/figurines/{uid}/base.stl",
        )
        self.assertEqual(
            self.repo.resolve_artifact_path(uid, "figurine.glb"),
            (job_dir / "figurine.glb").resolve(),
        )

        for bad_id in ("", "../etc", "not-a-uuid", f"{uid}/sub", f"{uid}\\sub", f"{uid}\x00"):
            with self.subTest(bad_id=bad_id):
                with self.assertRaises(ProValidationError):
                    self.repo.prepare_job_dir(bad_id)
                with self.assertRaises(ProValidationError):
                    self.repo.save_input_mesh(bad_id, "hero.glb", b"data")
                with self.assertRaises(ProValidationError):
                    self.repo.resolve_artifact_path(bad_id, "figurine.stl")
                with self.assertRaises(ProValidationError):
                    self.repo.public_url(bad_id, "figurine.stl")

        for bad_input_name in ("", "../evil.glb", "dir/hero.glb", "dir\\hero.obj", "hero.stl", "hero.exe", "hero\x00.glb"):
            with self.subTest(bad_input_name=bad_input_name):
                with self.assertRaises(ProValidationError):
                    self.repo.save_input_mesh(uid, bad_input_name, b"data")

        with self.assertRaises(ProValidationError):
            self.repo.save_input_mesh(uid, "hero.glb", b"")

        for bad_out in ("", "../secret.stl", "sub/figurine.stl", "input.glb", "evil.exe", "figurine.stl\x00"):
            with self.subTest(bad_out=bad_out):
                with self.assertRaises(ProValidationError):
                    self.repo.public_url(uid, bad_out)
                with self.assertRaises(ProValidationError):
                    self.repo.resolve_artifact_path(uid, bad_out)

    def test_upload_filename_validator_strips_dirs_and_enforces_extensions(self) -> None:
        self.assertEqual(validate_figurine_upload_filename("C:\\Users\\demo\\mesh.GLB"), "input.glb")
        self.assertEqual(validate_figurine_upload_filename("../../folder/figure.obj"), "input.obj")
        for bad in (None, "", "   ", "..", "mesh.stl", "mesh.fbx", "mesh\x00.glb"):
            with self.subTest(bad=bad):
                with self.assertRaises(ProValidationError):
                    validate_figurine_upload_filename(bad)  # type: ignore[arg-type]

    def test_adapter_happy_path_and_flags(self) -> None:
        captured_cmds: list[list[str]] = []
        captured_configs: list[dict[str, Any]] = []

        def fake_runner(cmd, **kwargs):
            captured_cmds.append(list(cmd))
            cfg_path = Path(cmd[cmd.index("--config") + 1])
            out_dir = Path(cmd[cmd.index("--out-dir") + 1])
            metrics_path = Path(cmd[cmd.index("--metrics") + 1])
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            captured_configs.append(cfg)
            (out_dir / "figurine.stl").write_bytes(b"stl-data")
            (out_dir / "figurine.glb").write_bytes(b"glb-data")
            files = ["figurine.stl", "figurine.glb"]
            if cfg.get("add_base") and cfg.get("base_mode") == "separate":
                (out_dir / "base.stl").write_bytes(b"base-stl")
                files.insert(1, "base.stl")
            metrics_path.write_text(
                json.dumps(
                    {
                        "is_manifold": True,
                        "non_manifold_edges": 0,
                        "verts": 18000,
                        "tris": 36000,
                        "dimensions_mm": {"x": 50.0, "y": 42.0, "z": cfg["target_height_mm"]},
                        "volume_cm3": 85.2,
                        "files": files,
                        "warnings": [],
                        "relief_applied": True,
                    }
                ),
                encoding="utf-8",
            )
            return SimpleNamespace(returncode=0, stdout="ok", stderr="")

        adapter = FigurineBlenderAdapter(
            blender_bin="/fake/blender",
            timeout_s=90,
            runner=fake_runner,
            script_path=self.dummy_script,
        )
        self.assertTrue(adapter.availability()["blender_available"])
        self.assertEqual(resolve_figurine_timeout_s(5), 15)

        out_dir = self.root / "out_sep"
        cfg = FigurinePrintConfig(
            printer_profile=PrinterProfile.FDM_FILAMENT,
            target_height_mm=165.0,
            add_base=True,
            base_mode=FigurineBaseMode.SEPARATE,
        )
        metrics = adapter.process(self.dummy_glb, cfg, out_dir)
        self.assertTrue(metrics.is_manifold)
        self.assertEqual(metrics.files, ("figurine.stl", "base.stl", "figurine.glb"))
        self.assertEqual(metrics.dimensions_mm.z, 165.0)
        self.assertTrue(metrics.relief_applied)

        self.assertEqual(len(captured_cmds), 1)
        cmd = captured_cmds[0]
        self.assertIn("--background", cmd)
        self.assertIn("--factory-startup", cmd)
        self.assertIn("--python-exit-code", cmd)
        self.assertEqual(cmd[cmd.index("--python-exit-code") + 1], "1")
        self.assertEqual(captured_configs[0]["printer_profile"], "fdm_filament")

    def test_adapter_error_handling_with_fake_runner(self) -> None:
        out_dir = self.root / "out_err"

        # Invalid config / missing input / bad extension
        base_adapter = FigurineBlenderAdapter(
            blender_bin="/fake/blender",
            script_path=self.dummy_script,
            runner=lambda *a, **kw: SimpleNamespace(returncode=0, stdout="", stderr=""),
        )
        with self.assertRaises(ProValidationError):
            base_adapter.process(self.dummy_glb, "bad-cfg", out_dir)  # type: ignore[arg-type]
        with self.assertRaises(ProValidationError):
            base_adapter.process(self.root / "missing.glb", FigurinePrintConfig(), out_dir)
        bad_ext = self.root / "bad.stl"
        bad_ext.write_bytes(b"stl")
        with self.assertRaises(ProValidationError):
            base_adapter.process(bad_ext, FigurinePrintConfig(), out_dir)

        # Missing script -> unavailable (503 path)
        missing_script_adapter = FigurineBlenderAdapter(
            blender_bin="/fake/blender",
            script_path=self.root / "does_not_exist.py",
        )
        self.assertFalse(missing_script_adapter.availability()["blender_available"])
        with self.assertRaises(ProEngineUnavailableError):
            missing_script_adapter.process(self.dummy_glb, FigurinePrintConfig(), out_dir)

        # Non-zero exit code -> ProBlenderError
        exit1 = FigurineBlenderAdapter(
            blender_bin="/fake/blender",
            script_path=self.dummy_script,
            runner=lambda *a, **kw: SimpleNamespace(returncode=1, stdout="", stderr="voxel remesh failed"),
        )
        with self.assertRaises(ProBlenderError) as ctx_exit:
            exit1.process(self.dummy_glb, FigurinePrintConfig(), out_dir)
        self.assertIn("exit=1", str(ctx_exit.exception))
        self.assertIn("voxel remesh failed", str(ctx_exit.exception))

        # Timeout -> ProBlenderError
        def timeout_runner(*args, **kwargs):
            raise subprocess.TimeoutExpired(cmd=args[0], timeout=20)

        timed_out = FigurineBlenderAdapter(
            blender_bin="/fake/blender",
            timeout_s=20,
            script_path=self.dummy_script,
            runner=timeout_runner,
        )
        with self.assertRaises(ProBlenderError) as ctx_to:
            timed_out.process(self.dummy_glb, FigurinePrintConfig(), out_dir)
        self.assertIn("timed out", str(ctx_to.exception))

        # OSError launching binary -> ProBlenderError
        def oserror_runner(*args, **kwargs):
            raise FileNotFoundError("no such binary")

        os_err = FigurineBlenderAdapter(
            blender_bin="/fake/blender",
            script_path=self.dummy_script,
            runner=oserror_runner,
        )
        with self.assertRaises(ProBlenderError) as ctx_os:
            os_err.process(self.dummy_glb, FigurinePrintConfig(), out_dir)
        self.assertIn("FileNotFoundError", str(ctx_os.exception))

        # Exit 0 but missing metrics.json -> ProBlenderError
        no_metrics = FigurineBlenderAdapter(
            blender_bin="/fake/blender",
            script_path=self.dummy_script,
            runner=lambda *a, **kw: SimpleNamespace(returncode=0, stdout="", stderr=""),
        )
        with self.assertRaises(ProBlenderError):
            no_metrics.process(self.dummy_glb, FigurinePrintConfig(), out_dir)

        # Invalid JSON metrics -> ProBlenderError
        def bad_json_runner(cmd, **kwargs):
            metrics_path = Path(cmd[cmd.index("--metrics") + 1])
            metrics_path.write_text("{not-valid-json", encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        bad_json = FigurineBlenderAdapter(
            blender_bin="/fake/blender",
            script_path=self.dummy_script,
            runner=bad_json_runner,
        )
        with self.assertRaises(ProBlenderError):
            bad_json.process(self.dummy_glb, FigurinePrintConfig(), out_dir)

        # Metrics present, but expected output file missing or empty -> ProBlenderError
        def missing_artifact_runner(cmd, **kwargs):
            out = Path(cmd[cmd.index("--out-dir") + 1])
            metrics_path = Path(cmd[cmd.index("--metrics") + 1])
            (out / "figurine.stl").write_bytes(b"stl-data")
            # Intentionally omit figurine.glb on disk
            metrics_path.write_text(
                json.dumps(
                    {
                        "is_manifold": True,
                        "non_manifold_edges": 0,
                        "verts": 100,
                        "tris": 200,
                        "dimensions_mm": {"x": 10.0, "y": 10.0, "z": 120.0},
                        "volume_cm3": 12.0,
                        "files": ["figurine.stl", "figurine.glb"],
                    }
                ),
                encoding="utf-8",
            )
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        missing_art = FigurineBlenderAdapter(
            blender_bin="/fake/blender",
            script_path=self.dummy_script,
            runner=missing_artifact_runner,
        )
        with self.assertRaises(ProBlenderError):
            missing_art.process(self.dummy_glb, FigurinePrintConfig(), self.root / "out_missing_glb")


class TestFigurineUseCaseAndApi(unittest.TestCase):
    """Covers prompt & prepare use cases, HTTP endpoints, error codes, and mounted static JS."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.pro_output = self.root / "pro"
        self.free_output = self.root / "free"
        self.repo = FilesystemFigurineRepository(self.pro_output)
        self.processor = _FakeFigurineProcessor()
        self.prompt_uc = BuildFigurinePromptUseCase()
        self.prepare_uc = PrepareFigurineUseCase(
            processor=self.processor,
            repository=self.repo,
            max_upload_bytes=1024 * 1024,
        )
        self.silent_logger = logging.getLogger("pro_studio.figurine.test_silent")
        self.silent_logger.addHandler(logging.NullHandler())
        self.silent_logger.propagate = False
        self.app = FastAPI()
        self.app.include_router(
            create_figurine_router(
                prompt_uc=self.prompt_uc,
                prepare_uc=self.prepare_uc,
                logger=self.silent_logger,
            )
        )
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_options_endpoint(self) -> None:
        resp = self.client.get("/api/pro/figurine/options")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["blender_available"])
        self.assertIsNone(body["reason"])
        profile_map = {item["value"]: item for item in body["printer_profiles"]}
        self.assertEqual(set(profile_map.keys()), {"sla_resin", "fdm_filament"})
        self.assertEqual(profile_map["sla_resin"]["defaults"]["target_height_mm"], 120.0)
        self.assertEqual(profile_map["fdm_filament"]["defaults"]["target_height_mm"], 160.0)
        self.assertEqual(body["supported_extensions"], [".glb", ".obj"])
        self.assertEqual(body["constraints"]["target_height_mm"], {"min": 50.0, "max": 300.0})
        self.assertEqual(body["prompt"]["defaults"]["view_mode"], "turnaround_2x2")
        view_modes = {item["value"] for item in body["prompt"]["view_modes"]}
        self.assertEqual(view_modes, {"turnaround_2x2", "single_front"})

    def test_prompt_endpoint_200_400_and_422(self) -> None:
        ok_default = self.client.post("/api/pro/figurine/prompt", json={})
        self.assertEqual(ok_default.status_code, 200)
        body = ok_default.json()
        self.assertIn("#808080", body["prompt"])
        self.assertIn("2x2 orthographic turnaround", body["prompt"])
        self.assertEqual(body["view_mode"], "turnaround_2x2")
        self.assertGreaterEqual(len(body["checklist"]), 4)

        ok_custom = self.client.post(
            "/api/pro/figurine/prompt",
            json={
                "view_mode": "single_front",
                "style": "animated_3d",
                "subject_scope": "isolate_right",
                "pose_mode": "compact_print_friendly",
                "complete_cropped_lower": False,
                "extra_notes": "short curly hair",
            },
        )
        self.assertEqual(ok_custom.status_code, 200)
        custom_body = ok_custom.json()
        self.assertIn("single full-body orthographic front view", custom_body["prompt"])
        self.assertIn("Isolate ONLY the subject on the right side", custom_body["prompt"])
        self.assertIn("Additional details: short curly hair.", custom_body["prompt"])

        bad_enum = self.client.post("/api/pro/figurine/prompt", json={"view_mode": "isometric"})
        self.assertEqual(bad_enum.status_code, 400)

        too_long = self.client.post(
            "/api/pro/figurine/prompt",
            json={"extra_notes": "x" * (EXTRA_NOTES_MAX_LEN + 1)},
        )
        self.assertEqual(too_long.status_code, 400)

        bad_type = self.client.post("/api/pro/figurine/prompt", json={"view_mode": ["bad"]})
        self.assertEqual(bad_type.status_code, 422)

    def test_prepare_endpoint_200_merged_and_separate_and_artifact_download(self) -> None:
        resp_sla = self.client.post(
            "/api/pro/figurine/prepare",
            files={"file": ("character.glb", b"glTF-binary-payload", "model/gltf-binary")},
            data={
                "printer_profile": "sla_resin",
                "target_height_mm": "135",
                "relief_strength": "0.25",
                "add_base": "true",
                "base_mode": "merged",
                "base_diameter_mm": "auto",
                "base_thickness_mm": "",
                "export_3mf": "false",
            },
        )
        self.assertEqual(resp_sla.status_code, 200)
        sla = resp_sla.json()
        self.assertTrue(sla["is_manifold"])
        self.assertEqual(sla["non_manifold_edges"], 0)
        self.assertEqual(sla["printer_profile"], "sla_resin")
        self.assertEqual(sla["target_height_mm"], 135.0)
        self.assertEqual(sla["dimensions_mm"]["z"], 135.0)
        self.assertEqual(sla["files"], ["figurine.stl", "figurine.glb"])
        self.assertIsNone(sla["base_stl_url"])
        self.assertEqual(sla["stl_url"], f"/pro-outputs/figurines/{sla['job_id']}/figurine.stl")
        self.assertEqual(sla["glb_url"], f"/pro-outputs/figurines/{sla['job_id']}/figurine.glb")

        # Artifact download endpoint (200, 400, 404)
        dl_ok = self.client.get(f"/api/pro/figurine/files/{sla['job_id']}/figurine.stl")
        self.assertEqual(dl_ok.status_code, 200)
        self.assertIn(b"solid figurine", dl_ok.content)
        dl_404 = self.client.get(f"/api/pro/figurine/files/{sla['job_id']}/base.stl")
        self.assertEqual(dl_404.status_code, 404)
        dl_400_id = self.client.get("/api/pro/figurine/files/not-a-uuid/figurine.stl")
        self.assertEqual(dl_400_id.status_code, 400)
        dl_400_name = self.client.get(f"/api/pro/figurine/files/{sla['job_id']}/input.glb")
        self.assertEqual(dl_400_name.status_code, 400)

        # Separate base + .obj uploaded via alternate 'mesh' field name
        resp_fdm = self.client.post(
            "/api/pro/figurine/prepare",
            files={"mesh": ("statue.obj", b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", "text/plain")},
            data={
                "printer_profile": "fdm_filament",
                "add_base": "true",
                "base_mode": "separate",
                "base_diameter_mm": "80",
                "base_thickness_mm": "5.5",
                "export_3mf": "true",
            },
        )
        self.assertEqual(resp_fdm.status_code, 200)
        fdm = resp_fdm.json()
        self.assertEqual(fdm["printer_profile"], "fdm_filament")
        self.assertEqual(fdm["target_height_mm"], 160.0)
        self.assertEqual(fdm["base_diameter_mm"], 80.0)
        self.assertEqual(fdm["base_thickness_mm"], 5.5)
        self.assertEqual(fdm["files"], ["figurine.stl", "base.stl", "figurine.glb"])
        self.assertEqual(fdm["base_stl_url"], f"/pro-outputs/figurines/{fdm['job_id']}/base.stl")
        self.assertTrue(len(fdm["warnings"]) >= 1)

    def test_prepare_endpoint_400_and_422_validation_errors(self) -> None:
        # Missing file upload -> 400
        resp_missing = self.client.post("/api/pro/figurine/prepare", data={"printer_profile": "sla_resin"})
        self.assertEqual(resp_missing.status_code, 400)

        # Empty file -> 400
        resp_empty = self.client.post(
            "/api/pro/figurine/prepare",
            files={"file": ("empty.glb", b"", "model/gltf-binary")},
        )
        self.assertEqual(resp_empty.status_code, 400)

        # Unsupported extension -> 400
        resp_ext = self.client.post(
            "/api/pro/figurine/prepare",
            files={"file": ("bad.txt", b"hello", "text/plain")},
        )
        self.assertEqual(resp_ext.status_code, 400)

        # Exceeds max_upload_bytes (1 MB in setUp) -> 400
        resp_big = self.client.post(
            "/api/pro/figurine/prepare",
            files={"file": ("huge.glb", b"0" * (1024 * 1024 + 1), "model/gltf-binary")},
        )
        self.assertEqual(resp_big.status_code, 400)

        # Out-of-range height -> 400
        resp_height = self.client.post(
            "/api/pro/figurine/prepare",
            files={"file": ("hero.glb", b"glb", "model/gltf-binary")},
            data={"target_height_mm": "500"},
        )
        self.assertEqual(resp_height.status_code, 400)

        # Non-numeric optional float -> 400
        resp_nan_str = self.client.post(
            "/api/pro/figurine/prepare",
            files={"file": ("hero.glb", b"glb", "model/gltf-binary")},
            data={"target_height_mm": "tall"},
        )
        self.assertEqual(resp_nan_str.status_code, 400)

        # Invalid profile -> 400
        resp_profile = self.client.post(
            "/api/pro/figurine/prepare",
            files={"file": ("hero.glb", b"glb", "model/gltf-binary")},
            data={"printer_profile": "metal_dmls"},
        )
        self.assertEqual(resp_profile.status_code, 400)

        # Invalid boolean form field -> 422 (FastAPI Form validation)
        resp_422 = self.client.post(
            "/api/pro/figurine/prepare",
            files={"file": ("hero.glb", b"glb", "model/gltf-binary")},
            data={"add_base": "not-a-boolean"},
        )
        self.assertEqual(resp_422.status_code, 422)

    def test_prepare_endpoint_500_and_503_error_mapping(self) -> None:
        cases: tuple[tuple[_FakeFigurineProcessor, int, str | None], ...] = (
            (_FakeFigurineProcessor(available=False, reason="Blender binary missing"), 503, None),
            (_FakeFigurineProcessor(error=ProEngineUnavailableError("blender missing")), 503, None),
            (_FakeFigurineProcessor(error=ProBlenderError("boolean modifier crashed")), 500, None),
            (_FakeFigurineProcessor(error=ProDomainError("storage failure")), 500, None),
            (_FakeFigurineProcessor(error=RuntimeError("secret internal trace")), 500, "secret internal trace"),
        )
        for fake_proc, expected_status, forbidden_leak in cases:
            with self.subTest(expected_status=expected_status, error=type(fake_proc._error).__name__):
                uc = PrepareFigurineUseCase(processor=fake_proc, repository=self.repo)
                app = FastAPI()
                app.include_router(
                    create_figurine_router(
                        prompt_uc=self.prompt_uc,
                        prepare_uc=uc,
                        logger=self.silent_logger,
                    )
                )
                resp = TestClient(app).post(
                    "/api/pro/figurine/prepare",
                    files={"file": ("hero.glb", b"glb-bytes", "model/gltf-binary")},
                )
                self.assertEqual(resp.status_code, expected_status)
                if forbidden_leak is not None:
                    self.assertNotIn(forbidden_leak, resp.json()["detail"])

    def test_use_case_rejects_invalid_max_upload_bytes(self) -> None:
        for bad_limit in (0, -10, True, "1024"):
            with self.subTest(bad_limit=bad_limit):
                with self.assertRaises(ProValidationError):
                    PrepareFigurineUseCase(
                        processor=self.processor,
                        repository=self.repo,
                        max_upload_bytes=bad_limit,  # type: ignore[arg-type]
                    )

        with self.assertRaises(ProValidationError):
            self.prepare_uc.execute(PrepareFigurineCommand(input_bytes=b"", source_filename="a.glb"))

    def test_mounted_app_serves_figurine_js_and_routes(self) -> None:
        app = create_pro_app(
            pro_output_dir=self.pro_output,
            free_output_dir=self.free_output,
            log_path=self.root / "pro.log",
            gemini_client=_UnconfiguredGemini(),
        )
        client = TestClient(app)

        js_resp = client.get("/pro-static/figurine.js")
        self.assertEqual(js_resp.status_code, 200)
        self.assertIn("javascript", js_resp.headers.get("content-type", "").lower())
        self.assertIn("/api/pro/figurine/options", js_resp.text)
        self.assertIn("/api/pro/figurine/prompt", js_resp.text)
        self.assertIn("/api/pro/figurine/prepare", js_resp.text)

        opts_resp = client.get("/api/pro/figurine/options")
        self.assertEqual(opts_resp.status_code, 200)
        self.assertIn("printer_profiles", opts_resp.json())

        prompt_resp = client.post("/api/pro/figurine/prompt", json={})
        self.assertEqual(prompt_resp.status_code, 200)
        self.assertIn("#808080", prompt_resp.json()["prompt"])


if __name__ == "__main__":
    unittest.main()
