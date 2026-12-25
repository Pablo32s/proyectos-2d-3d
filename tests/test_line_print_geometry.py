"""CPU-only unit tests for Line-to-3D Phase 2 parametric geometry engine."""

from __future__ import annotations

import io
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw
import trimesh

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.line_print import (
    LinePrintSourceMode,
    LinePrintSpec,
    MeasureAxis,
    MeasureMode,
    MountStyle,
)
from pro_studio.domain.line_print_ports import LineExtractorPort, ParametricExtruderPort
from pro_studio.infrastructure.line_print import ParametricExtruder, SvgContourLoader


def _svg_square(size: float = 100.0) -> bytes:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}">'
        f'<rect x="0" y="0" width="{size}" height="{size}" fill="#000"/>'
        f"</svg>"
    ).encode("utf-8")


def _svg_two_islands() -> bytes:
    return (
        b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 60">'
        b'<rect x="0" y="0" width="40" height="40" fill="#000"/>'
        b'<rect x="70" y="0" width="40" height="40" fill="#000"/>'
        b"</svg>"
    )


def _svg_curved_path() -> bytes:
    return (
        b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        b'<path d="M 10 50 C 10 10, 90 10, 90 50 A 40 40 0 0 1 10 50 Z" fill="#000"/>'
        b"</svg>"
    )


def _png_square_logo() -> bytes:
    img = Image.new("RGBA", (120, 120), (255, 255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, 99, 99], fill=(0, 0, 0, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class TestLinePrintGeometry(unittest.TestCase):
    def setUp(self) -> None:
        self.loader = SvgContourLoader()
        self.extruder = ParametricExtruder()

    def test_adapters_satisfy_domain_ports(self) -> None:
        self.assertIsInstance(self.loader, LineExtractorPort)
        self.assertIsInstance(self.extruder, ParametricExtruderPort)

    def test_outer_mode_matches_target_within_0_05mm(self) -> None:
        target = 100.0
        wall = 3.0
        spec = LinePrintSpec(
            source_mode=LinePrintSourceMode.LOGO_OUTLINE,
            target_size_mm=target,
            measure_axis=MeasureAxis.WIDTH,
            measure_mode=MeasureMode.OUTER,
            wall_thickness_mm=wall,
            height_mm=5.0,
        )
        geom = self.loader.extract(_svg_square(50.0), filename="sq.svg", spec=spec)
        preview = self.extruder.preview(geom, spec)

        self.assertAlmostEqual(preview.outer_width_mm, target, delta=0.05)
        self.assertAlmostEqual(preview.outer_height_mm, target, delta=0.05)
        self.assertAlmostEqual(preview.inner_span_mm, target - 2.0 * wall, delta=0.05)
        self.assertEqual(preview.island_count, 1)
        self.assertFalse(preview.has_floating_islands)
        self.assertNotIn("island-warning", preview.svg_content)

    def test_inner_mode_matches_target_within_0_05mm(self) -> None:
        target = 80.0
        wall = 2.5
        spec = LinePrintSpec(
            source_mode=LinePrintSourceMode.LOGO_OUTLINE,
            target_size_mm=target,
            measure_axis=MeasureAxis.MAX_DIM,
            measure_mode=MeasureMode.INNER,
            wall_thickness_mm=wall,
            height_mm=4.0,
        )
        geom = self.loader.extract(_svg_square(40.0), filename="sq.svg", spec=spec)
        preview = self.extruder.preview(geom, spec)

        self.assertAlmostEqual(preview.inner_span_mm, target, delta=0.05)
        self.assertAlmostEqual(preview.outer_width_mm, target + 2.0 * wall, delta=0.05)
        self.assertAlmostEqual(preview.outer_height_mm, target + 2.0 * wall, delta=0.05)

    def test_center_mode_splits_wall_thickness_equally(self) -> None:
        target = 60.0
        wall = 4.0
        spec = LinePrintSpec(
            source_mode=LinePrintSourceMode.LOGO_OUTLINE,
            target_size_mm=target,
            measure_axis=MeasureAxis.WIDTH,
            measure_mode=MeasureMode.CENTER,
            wall_thickness_mm=wall,
        )
        geom = self.loader.extract(_svg_square(100.0), filename="sq.svg", spec=spec)
        preview = self.extruder.preview(geom, spec)

        self.assertAlmostEqual(preview.outer_width_mm, target + wall, delta=0.05)
        self.assertAlmostEqual(preview.inner_span_mm, target - wall, delta=0.05)

    def test_two_island_detection_tags_svg_warning(self) -> None:
        spec = LinePrintSpec(
            source_mode=LinePrintSourceMode.LOGO_OUTLINE,
            target_size_mm=110.0,
            measure_axis=MeasureAxis.WIDTH,
            measure_mode=MeasureMode.OUTER,
            wall_thickness_mm=2.0,
        )
        geom = self.loader.extract(_svg_two_islands(), filename="islands.svg", spec=spec)
        preview = self.extruder.preview(geom, spec)

        self.assertEqual(preview.island_count, 2)
        self.assertTrue(preview.has_floating_islands)
        self.assertIn('class="island-warning"', preview.svg_content)
        self.assertTrue(any("island" in w.lower() for w in preview.warnings))

    def test_raster_png_contour_extraction_and_curved_svg(self) -> None:
        spec = LinePrintSpec(
            source_mode=LinePrintSourceMode.LOGO_OUTLINE,
            target_size_mm=90.0,
            measure_axis=MeasureAxis.MAX_DIM,
            measure_mode=MeasureMode.OUTER,
            wall_thickness_mm=2.0,
        )
        png_geom = self.loader.extract(_png_square_logo(), filename="logo.png", spec=spec)
        png_preview = self.extruder.preview(png_geom, spec)
        self.assertAlmostEqual(png_preview.outer_width_mm, 90.0, delta=0.5)
        self.assertEqual(png_preview.island_count, 1)

        curve_geom = self.loader.extract(_svg_curved_path(), filename="curve.svg", spec=spec)
        curve_preview = self.extruder.preview(curve_geom, spec)
        self.assertAlmostEqual(
            max(curve_preview.outer_width_mm, curve_preview.outer_height_mm),
            90.0,
            delta=0.2,
        )

    def test_export_watertight_stl_for_all_mount_styles(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            for mount in (MountStyle.CUTOUT, MountStyle.STAND, MountStyle.PLAQUE):
                with self.subTest(mount_style=mount.value):
                    spec = LinePrintSpec(
                        source_mode=LinePrintSourceMode.LOGO_OUTLINE,
                        target_size_mm=70.0,
                        measure_axis=MeasureAxis.WIDTH,
                        measure_mode=MeasureMode.OUTER,
                        wall_thickness_mm=2.5,
                        height_mm=6.0,
                        mount_style=mount,
                        base_thickness_mm=2.0,
                    )
                    geom = self.loader.extract(_svg_square(50.0), filename="sq.svg", spec=spec)
                    out_stl = Path(tmpdir) / f"model_{mount.value}.stl"
                    metrics, is_watertight, tri_count = self.extruder.export_stl(
                        geom, spec, out_stl
                    )
                    self.assertTrue(out_stl.exists())
                    self.assertTrue(is_watertight, f"STL not watertight for {mount.value}")
                    self.assertGreater(tri_count, 0)

                    loaded = trimesh.load_mesh(str(out_stl), file_type="stl")
                    self.assertTrue(loaded.is_watertight)
                    if mount == MountStyle.CUTOUT:
                        self.assertAlmostEqual(metrics.outer_width_mm, 70.0, delta=0.05)
                        self.assertAlmostEqual(float(loaded.extents[2]), 6.0, delta=0.05)
                    elif mount == MountStyle.PLAQUE:
                        self.assertGreater(metrics.outer_width_mm, 70.0)
                        self.assertGreater(float(loaded.extents[2]), 6.0)
                    else:
                        self.assertGreater(metrics.outer_width_mm, 70.0)
                        self.assertTrue(np.isfinite(loaded.volume) and loaded.volume > 0.0)

    def test_invalid_inputs_raise_validation_error(self) -> None:
        spec = LinePrintSpec(
            source_mode=LinePrintSourceMode.LOGO_OUTLINE,
            target_size_mm=50.0,
        )
        with self.assertRaises(ProValidationError):
            self.loader.extract(b"", filename="empty.svg", spec=spec)
        with self.assertRaises(ProValidationError):
            self.loader.extract(
                b'<!DOCTYPE svg [<!ENTITY xxe "bad">]><svg/>',
                filename="bad.svg",
                spec=spec,
            )


if __name__ == "__main__":
    unittest.main()
