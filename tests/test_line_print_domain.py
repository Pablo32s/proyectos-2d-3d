"""CPU-only unit tests for Line-to-3D Phase 1 domain VOs, ports, and AST isolation."""

from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError
from pathlib import Path
import unittest

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.line_print import (
    LineArtDetail,
    LinePrintArtifacts,
    LinePrintPreviewResult,
    LinePrintSourceMode,
    LinePrintSpec,
    MeasureAxis,
    MeasureMode,
    MountStyle,
)
from pro_studio.domain.line_print_ports import (
    LineExtractorPort,
    LinePrintRepositoryPort,
    ParametricExtruderPort,
)

FORBIDDEN_IMPORTS: frozenset[str] = frozenset(
    {
        "bpy",
        "torch",
        "hy3dgen",
        "trimesh",
        "shapely",
        "manifold3d",
        "cv2",
        "onnxruntime",
    }
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _imported_roots(file_path: Path) -> set[str]:
    tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    return roots


class _FakeExtractor:
    def extract(self, raw_bytes: bytes, *, filename: str, spec: LinePrintSpec) -> dict[str, object]:
        return {"polylines": [], "filename": filename, "size": len(raw_bytes)}


class _FakeExtruder:
    def preview(self, geometry: object, spec: LinePrintSpec) -> LinePrintPreviewResult:
        return LinePrintPreviewResult(
            svg_content="<svg/>",
            outer_width_mm=spec.target_size_mm,
            outer_height_mm=spec.target_size_mm,
            inner_span_mm=max(0.0, spec.target_size_mm - 2.0 * spec.wall_thickness_mm),
            island_count=1,
            has_floating_islands=False,
            warnings=spec.warnings,
        )

    def export_stl(
        self,
        geometry: object,
        spec: LinePrintSpec,
        output_stl_path: Path,
    ) -> tuple[LinePrintPreviewResult, bool, int]:
        return (self.preview(geometry, spec), True, 12)


class _FakeRepository:
    def allocate_asset_id(self) -> str:
        return "00000000-0000-0000-0000-000000000001"

    def asset_dir(self, asset_id: str) -> Path:
        return Path("outputs/pro/line-print") / asset_id

    def save_artifacts(
        self,
        asset_id: str,
        *,
        stl_path: Path,
        svg_content: str,
        metrics: LinePrintPreviewResult,
        is_watertight: bool,
        triangle_count: int,
    ) -> LinePrintArtifacts:
        return LinePrintArtifacts(
            asset_id=asset_id,
            stl_path=str(stl_path),
            svg_path=str(self.asset_dir(asset_id) / "preview.svg"),
            metrics=metrics,
            is_watertight=is_watertight,
            triangle_count=triangle_count,
        )

    def public_url(self, asset_id: str, filename: str) -> str:
        return f"/outputs/pro/line-print/{asset_id}/{filename}"


class TestLinePrintDomain(unittest.TestCase):
    def test_spec_defaults_and_immutability(self) -> None:
        spec = LinePrintSpec(
            source_mode=LinePrintSourceMode.LOGO_OUTLINE,
            target_size_mm=100,
        )
        self.assertEqual(spec.source_mode, LinePrintSourceMode.LOGO_OUTLINE)
        self.assertEqual(spec.target_size_mm, 100.0)
        self.assertEqual(spec.measure_axis, MeasureAxis.MAX_DIM)
        self.assertEqual(spec.measure_mode, MeasureMode.OUTER)
        self.assertEqual(spec.wall_thickness_mm, 2.0)
        self.assertEqual(spec.height_mm, 4.0)
        self.assertEqual(spec.clearance_mm, 0.0)
        self.assertEqual(spec.mount_style, MountStyle.CUTOUT)
        self.assertEqual(spec.base_thickness_mm, 2.0)
        self.assertEqual(spec.simplify_tolerance, 0.2)
        self.assertTrue(spec.remove_bg)
        self.assertEqual(spec.lineart_detail, LineArtDetail.MEDIUM)
        self.assertEqual(spec.warnings, ())

        with self.assertRaises(FrozenInstanceError):
            spec.target_size_mm = 150.0  # type: ignore[misc]

    def test_spec_enum_string_coercion_and_invalid_enum(self) -> None:
        spec = LinePrintSpec(
            source_mode="photo_lineart",  # type: ignore[arg-type]
            target_size_mm=80.0,
            measure_axis="WIDTH",  # type: ignore[arg-type]
            measure_mode="inner",  # type: ignore[arg-type]
            mount_style="plaque",  # type: ignore[arg-type]
            lineart_detail="high",  # type: ignore[arg-type]
        )
        self.assertEqual(spec.source_mode, LinePrintSourceMode.PHOTO_LINEART)
        self.assertEqual(spec.measure_axis, MeasureAxis.WIDTH)
        self.assertEqual(spec.measure_mode, MeasureMode.INNER)
        self.assertEqual(spec.mount_style, MountStyle.PLAQUE)
        self.assertEqual(spec.lineart_detail, LineArtDetail.HIGH)

        with self.assertRaises(ProValidationError):
            LinePrintSpec(source_mode="unknown", target_size_mm=50.0)  # type: ignore[arg-type]
        with self.assertRaises(ProValidationError):
            LinePrintSpec(
                source_mode=LinePrintSourceMode.LOGO_SOLID,
                target_size_mm=50.0,
                measure_mode="diagonal",  # type: ignore[arg-type]
            )
        with self.assertRaises(ProValidationError):
            LinePrintSpec(
                source_mode=LinePrintSourceMode.LOGO_SOLID,
                target_size_mm=50.0,
                mount_style="hook",  # type: ignore[arg-type]
            )

    def test_spec_range_boundaries(self) -> None:
        spec_min = LinePrintSpec(
            source_mode=LinePrintSourceMode.LOGO_SOLID,
            target_size_mm=10.0,
            wall_thickness_mm=0.8,
            height_mm=0.8,
            clearance_mm=-2.0,
            base_thickness_mm=0.6,
            simplify_tolerance=0.0,
        )
        spec_max = LinePrintSpec(
            source_mode=LinePrintSourceMode.LOGO_SOLID,
            target_size_mm=400.0,
            wall_thickness_mm=20.0,
            height_mm=100.0,
            clearance_mm=5.0,
            base_thickness_mm=10.0,
            simplify_tolerance=5.0,
        )
        self.assertEqual(spec_min.target_size_mm, 10.0)
        self.assertEqual(spec_max.target_size_mm, 400.0)

        invalid_cases: list[dict[str, object]] = [
            {"target_size_mm": 9.99},
            {"target_size_mm": 400.01},
            {"target_size_mm": float("nan")},
            {"target_size_mm": float("inf")},
            {"target_size_mm": True},
            {"wall_thickness_mm": 0.79},
            {"wall_thickness_mm": 20.01},
            {"height_mm": 0.79},
            {"height_mm": 100.01},
            {"clearance_mm": -2.01},
            {"clearance_mm": 5.01},
            {"base_thickness_mm": 0.59},
            {"base_thickness_mm": 10.01},
            {"simplify_tolerance": -0.01},
            {"simplify_tolerance": 5.01},
            {"remove_bg": "yes"},
        ]
        for overrides in invalid_cases:
            kwargs: dict[str, object] = {
                "source_mode": LinePrintSourceMode.LOGO_OUTLINE,
                "target_size_mm": 100.0,
            }
            kwargs.update(overrides)
            with self.subTest(overrides=overrides):
                with self.assertRaises(ProValidationError):
                    LinePrintSpec(**kwargs)  # type: ignore[arg-type]

    def test_nozzle_warning_threshold(self) -> None:
        thin_spec = LinePrintSpec(
            source_mode=LinePrintSourceMode.LOGO_OUTLINE,
            target_size_mm=100.0,
            wall_thickness_mm=1.19,
        )
        self.assertEqual(len(thin_spec.warnings), 1)
        self.assertIn("nozzle", thin_spec.warnings[0].lower())
        self.assertIn("1.2", thin_spec.warnings[0])

        safe_spec = LinePrintSpec(
            source_mode=LinePrintSourceMode.LOGO_OUTLINE,
            target_size_mm=100.0,
            wall_thickness_mm=1.2,
        )
        self.assertEqual(safe_spec.warnings, ())

    def test_preview_result_and_artifacts_validation(self) -> None:
        preview = LinePrintPreviewResult(
            svg_content='<svg viewBox="0 0 10 10"></svg>',
            outer_width_mm=100.0,
            outer_height_mm=50.0,
            inner_span_mm=96.0,
            island_count=2,
            has_floating_islands=True,
            warnings=("Floating island detected.",),
        )
        self.assertTrue(preview.has_floating_islands)
        self.assertEqual(preview.island_count, 2)
        with self.assertRaises(FrozenInstanceError):
            preview.island_count = 1  # type: ignore[misc]

        artifacts = LinePrintArtifacts(
            asset_id="abc-123",
            stl_path="/tmp/model.stl",
            svg_path="/tmp/preview.svg",
            metrics=preview,
            is_watertight=True,
            triangle_count=240,
        )
        self.assertTrue(artifacts.is_watertight)
        self.assertEqual(artifacts.triangle_count, 240)
        with self.assertRaises(FrozenInstanceError):
            artifacts.is_watertight = False  # type: ignore[misc]

        with self.assertRaises(ProValidationError):
            LinePrintPreviewResult(
                svg_content="<svg/>",
                outer_width_mm=-1.0,
                outer_height_mm=10.0,
                inner_span_mm=8.0,
                island_count=1,
                has_floating_islands=False,
            )
        with self.assertRaises(ProValidationError):
            LinePrintPreviewResult(
                svg_content="<svg/>",
                outer_width_mm=10.0,
                outer_height_mm=10.0,
                inner_span_mm=8.0,
                island_count=True,  # type: ignore[arg-type]
                has_floating_islands=False,
            )
        with self.assertRaises(ProValidationError):
            LinePrintArtifacts(
                asset_id="",
                stl_path="/tmp/model.stl",
                svg_path="/tmp/preview.svg",
                metrics=preview,
                is_watertight=True,
                triangle_count=12,
            )
        with self.assertRaises(ProValidationError):
            LinePrintArtifacts(
                asset_id="abc-123",
                stl_path="/tmp/model.stl",
                svg_path="/tmp/preview.svg",
                metrics=preview,
                is_watertight=True,
                triangle_count=-5,
            )

    def test_ports_runtime_checkable(self) -> None:
        self.assertIsInstance(_FakeExtractor(), LineExtractorPort)
        self.assertIsInstance(_FakeExtruder(), ParametricExtruderPort)
        self.assertIsInstance(_FakeRepository(), LinePrintRepositoryPort)

    def test_ast_isolation_no_forbidden_imports(self) -> None:
        checked_files = (
            REPO_ROOT / "pro_studio" / "domain" / "line_print.py",
            REPO_ROOT / "pro_studio" / "domain" / "line_print_ports.py",
            REPO_ROOT / "tests" / "test_line_print_domain.py",
        )
        for path in checked_files:
            with self.subTest(file=str(path)):
                imported = _imported_roots(path)
                violations = sorted(imported & FORBIDDEN_IMPORTS)
                self.assertEqual(
                    violations,
                    [],
                    f"Forbidden imports found in {path}: {violations}",
                )


if __name__ == "__main__":
    unittest.main()
