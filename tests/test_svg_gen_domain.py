"""Unit tests for svg_gen domain value objects, ports, and AST isolation."""

from __future__ import annotations

import ast
import math
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.svg_gen import (
    SvgGenConfig,
    SvgGenResult,
    SvgInteriorMode,
    SvgMode,
    SvgViewBoxPreset,
)
from pro_studio.domain.svg_gen_ports import (
    SvgGenRepositoryPort,
    SvgVectorizerPort,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_IMPORTS = frozenset(
    {
        "torch",
        "bpy",
        "hy3dgen",
        "trimesh",
        "shapely",
        "manifold3d",
        "cv2",
        "vtracer",
        "onnxruntime",
    }
)


def _find_forbidden_imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                if root in FORBIDDEN_IMPORTS:
                    violations.append(f"{path}:{node.lineno}: import {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            root = node.module.split(".", 1)[0]
            if root in FORBIDDEN_IMPORTS:
                violations.append(
                    f"{path}:{node.lineno}: from {node.module} import ..."
                )
    return violations


class _DummyVectorizer:
    def vectorize(self, image_bytes: bytes, config: SvgGenConfig) -> SvgGenResult:
        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"></svg>'
        return SvgGenResult(
            asset_id="",
            filename="",
            svg_content=svg,
            svg_url="",
            viewbox="0 0 24 24",
            path_count=0,
            byte_size=len(svg.encode("utf-8")),
            mode=config.mode,
        )


class _DummyRepository:
    def allocate_asset_id(self) -> str:
        return "00000000-0000-0000-0000-000000000001"

    def save_svg(self, asset_id: str, stem: str, svg_content: str) -> Path:
        return Path(f"outputs/pro/svg-gen/{asset_id}/{stem}.svg")

    def public_url(self, asset_id: str, filename: str) -> str:
        return f"/outputs/pro/svg-gen/{asset_id}/{filename}"


class TestSvgGenEnumsAndDefaults(unittest.TestCase):
    def test_enum_values(self) -> None:
        self.assertEqual(
            [m.value for m in SvgMode],
            ["mono_icon", "multicolor", "outline"],
        )
        self.assertEqual(
            [p.value for p in SvgViewBoxPreset],
            ["original", "icon_24", "icon_32", "icon_64"],
        )
        self.assertEqual(
            [m.value for m in SvgInteriorMode],
            ["silhouette", "luma_cutout", "color_edges"],
        )

    def test_config_defaults(self) -> None:
        cfg = SvgGenConfig()
        self.assertEqual(cfg.mode, SvgMode.MONO_ICON)
        self.assertTrue(cfg.remove_bg)
        self.assertEqual(cfg.threshold, 128)
        self.assertFalse(cfg.invert)
        self.assertIsNone(cfg.color_count)
        self.assertFalse(cfg.use_css_vars)
        self.assertEqual(cfg.simplify_tolerance, 1.0)
        self.assertIsInstance(cfg.simplify_tolerance, float)
        self.assertEqual(cfg.min_area_px, 16)
        self.assertEqual(cfg.stroke_width, 2.0)
        self.assertIsInstance(cfg.stroke_width, float)
        self.assertEqual(cfg.viewbox_preset, SvgViewBoxPreset.ICON_24)
        self.assertTrue(cfg.use_current_color)
        self.assertEqual(cfg.precision, 2)
        self.assertEqual(cfg.interior_mode, SvgInteriorMode.SILHOUETTE)
        self.assertEqual(cfg.detail_threshold, 0.50)
        self.assertEqual(cfg.cutout_width_px, 2.0)

    def test_config_is_immutable(self) -> None:
        cfg = SvgGenConfig()
        with self.assertRaises(FrozenInstanceError):
            cfg.threshold = 200  # type: ignore[misc]

    def test_result_defaults_and_immutability(self) -> None:
        res = SvgGenResult(
            asset_id="abc",
            filename="icon.svg",
            svg_content="<svg/>",
            svg_url="/outputs/pro/svg-gen/abc/icon.svg",
            viewbox="0 0 24 24",
            path_count=1,
            byte_size=6,
            mode=SvgMode.MULTICOLOR,
            detected_colors=("#11aa22", "#FF0000"),
        )
        self.assertEqual(res.detected_colors, ("#11AA22", "#FF0000"))
        self.assertEqual(res.backend_used, "")
        self.assertIsNone(res.warning)
        with self.assertRaises(FrozenInstanceError):
            res.path_count = 2  # type: ignore[misc]


class TestSvgGenConfigValidation(unittest.TestCase):
    def test_color_count_none_and_bounds(self) -> None:
        self.assertIsNone(SvgGenConfig(color_count=None).color_count)
        self.assertEqual(SvgGenConfig(color_count=2).color_count, 2)
        self.assertEqual(SvgGenConfig(color_count=12).color_count, 12)
        for bad in (1, 0, -3, 13, True, False, 4.0, "4"):
            with self.subTest(color_count=bad):
                with self.assertRaises(ProValidationError):
                    SvgGenConfig(color_count=bad)  # type: ignore[arg-type]

    def test_threshold_bounds(self) -> None:
        self.assertEqual(SvgGenConfig(threshold=1).threshold, 1)
        self.assertEqual(SvgGenConfig(threshold=254).threshold, 254)
        for bad in (0, 255, -1, True, 128.0):
            with self.subTest(threshold=bad):
                with self.assertRaises(ProValidationError):
                    SvgGenConfig(threshold=bad)  # type: ignore[arg-type]

    def test_simplify_tolerance_bounds(self) -> None:
        cfg_zero = SvgGenConfig(simplify_tolerance=0)
        self.assertEqual(cfg_zero.simplify_tolerance, 0.0)
        self.assertIsInstance(cfg_zero.simplify_tolerance, float)
        self.assertEqual(SvgGenConfig(simplify_tolerance=10.0).simplify_tolerance, 10.0)
        for bad in (-0.1, 10.1, math.nan, math.inf, -math.inf, True, "1.0"):
            with self.subTest(simplify_tolerance=bad):
                with self.assertRaises(ProValidationError):
                    SvgGenConfig(simplify_tolerance=bad)  # type: ignore[arg-type]

    def test_min_area_px_bounds(self) -> None:
        self.assertEqual(SvgGenConfig(min_area_px=1).min_area_px, 1)
        self.assertEqual(SvgGenConfig(min_area_px=10000).min_area_px, 10000)
        for bad in (0, -5, 10001, False, 16.0):
            with self.subTest(min_area_px=bad):
                with self.assertRaises(ProValidationError):
                    SvgGenConfig(min_area_px=bad)  # type: ignore[arg-type]

    def test_stroke_width_bounds(self) -> None:
        self.assertEqual(SvgGenConfig(stroke_width=0.5).stroke_width, 0.5)
        self.assertEqual(SvgGenConfig(stroke_width=12).stroke_width, 12.0)
        for bad in (0.49, 12.01, math.nan, math.inf, True, "2.0"):
            with self.subTest(stroke_width=bad):
                with self.assertRaises(ProValidationError):
                    SvgGenConfig(stroke_width=bad)  # type: ignore[arg-type]

    def test_precision_bounds(self) -> None:
        self.assertEqual(SvgGenConfig(precision=0).precision, 0)
        self.assertEqual(SvgGenConfig(precision=4).precision, 4)
        for bad in (-1, 5, True, 2.0):
            with self.subTest(precision=bad):
                with self.assertRaises(ProValidationError):
                    SvgGenConfig(precision=bad)  # type: ignore[arg-type]

    def test_enum_and_bool_type_guards(self) -> None:
        with self.assertRaises(ProValidationError):
            SvgGenConfig(mode="mono_icon")  # type: ignore[arg-type]
        with self.assertRaises(ProValidationError):
            SvgGenConfig(viewbox_preset="icon_24")  # type: ignore[arg-type]
        with self.assertRaises(ProValidationError):
            SvgGenConfig(remove_bg=1)  # type: ignore[arg-type]
        with self.assertRaises(ProValidationError):
            SvgGenConfig(invert="false")  # type: ignore[arg-type]
        with self.assertRaises(ProValidationError):
            SvgGenConfig(use_css_vars=0)  # type: ignore[arg-type]
        with self.assertRaises(ProValidationError):
            SvgGenConfig(use_current_color="yes")  # type: ignore[arg-type]
        with self.assertRaises(ProValidationError):
            SvgGenConfig(interior_mode="color_edges")  # type: ignore[arg-type]

    def test_detail_threshold_and_cutout_width_bounds(self) -> None:
        self.assertEqual(SvgGenConfig(detail_threshold=0.05).detail_threshold, 0.05)
        self.assertEqual(SvgGenConfig(detail_threshold=0.95).detail_threshold, 0.95)
        for bad in (0.04, 0.96, math.nan, math.inf, -math.inf, True, "0.5"):
            with self.subTest(detail_threshold=bad):
                with self.assertRaises(ProValidationError):
                    SvgGenConfig(detail_threshold=bad)  # type: ignore[arg-type]

        self.assertEqual(SvgGenConfig(cutout_width_px=0.5).cutout_width_px, 0.5)
        self.assertEqual(SvgGenConfig(cutout_width_px=12).cutout_width_px, 12.0)
        for bad in (0.49, 12.01, math.nan, math.inf, False, "2.0"):
            with self.subTest(cutout_width_px=bad):
                with self.assertRaises(ProValidationError):
                    SvgGenConfig(cutout_width_px=bad)  # type: ignore[arg-type]


class TestSvgGenResultValidation(unittest.TestCase):
    def _make_result(self, **overrides: object) -> SvgGenResult:
        kwargs: dict[str, object] = {
            "asset_id": "asset-1",
            "filename": "logo.svg",
            "svg_content": "<svg/>",
            "svg_url": "/outputs/pro/svg-gen/asset-1/logo.svg",
            "viewbox": "0 0 24 24",
            "path_count": 3,
            "byte_size": 120,
            "mode": SvgMode.MONO_ICON,
        }
        kwargs.update(overrides)
        return SvgGenResult(**kwargs)  # type: ignore[arg-type]

    def test_invalid_counts_and_types(self) -> None:
        for field in ("path_count", "byte_size"):
            for bad in (-1, True, 1.5, "1"):
                with self.subTest(field=field, value=bad):
                    with self.assertRaises(ProValidationError):
                        self._make_result(**{field: bad})
        with self.assertRaises(ProValidationError):
            self._make_result(mode="outline")
        with self.assertRaises(ProValidationError):
            self._make_result(warning=123)

    def test_detected_colors_validation(self) -> None:
        with self.assertRaises(ProValidationError):
            self._make_result(detected_colors=["#FFFFFF"])
        for bad_color in ("#FFF", "FFFFFF", "#GGGGGG", "#1234567", 123):
            with self.subTest(color=bad_color):
                with self.assertRaises(ProValidationError):
                    self._make_result(detected_colors=(bad_color,))


class TestSvgGenPortsAndIsolation(unittest.TestCase):
    def test_runtime_checkable_protocols(self) -> None:
        self.assertIsInstance(_DummyVectorizer(), SvgVectorizerPort)
        self.assertIsInstance(_DummyRepository(), SvgGenRepositoryPort)
        self.assertNotIsInstance(object(), SvgVectorizerPort)
        self.assertNotIsInstance(object(), SvgGenRepositoryPort)

    def test_ast_isolation_no_forbidden_imports(self) -> None:
        targets = [
            REPO_ROOT / "pro_studio" / "domain" / "svg_gen.py",
            REPO_ROOT / "pro_studio" / "domain" / "svg_gen_ports.py",
            REPO_ROOT / "tests" / "test_svg_gen_domain.py",
        ]
        violations: list[str] = []
        for target in targets:
            violations.extend(_find_forbidden_imports(target))
        self.assertEqual(violations, [], msg="\n".join(violations))


if __name__ == "__main__":
    unittest.main()
