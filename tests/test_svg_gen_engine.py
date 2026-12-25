"""CPU-only unit tests for the svg_gen vectorizer and SVG optimizer engine."""

from __future__ import annotations

import ast
import io
import math
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.svg_gen import (
    SvgGenConfig,
    SvgInteriorMode,
    SvgMode,
    SvgViewBoxPreset,
)
from pro_studio.domain.svg_gen_ports import SvgVectorizerPort
from pro_studio.infrastructure.svg_gen import RasterToSvgVectorizer

SVG_NS = "{http://www.w3.org/2000/svg}"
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


def _png_bytes(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _make_square_with_hole() -> bytes:
    img = Image.new("RGBA", (96, 96), (255, 255, 255, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle((12, 12, 84, 84), fill=(20, 20, 20, 255))
    draw.rectangle((32, 32, 64, 64), fill=(0, 0, 0, 0))
    return _png_bytes(img)


def _make_three_color_logo() -> bytes:
    img = Image.new("RGBA", (120, 80), (255, 255, 255, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle((6, 10, 38, 70), fill=(220, 40, 40, 255))
    draw.ellipse((44, 14, 78, 66), fill=(35, 175, 70, 255))
    draw.polygon([(84, 70), (100, 10), (114, 70)], fill=(35, 95, 225, 255))
    return _png_bytes(img)


def _make_simple_icon() -> bytes:
    img = Image.new("RGBA", (80, 60), (255, 255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.ellipse((15, 8, 65, 52), fill=(10, 10, 10, 255))
    return _png_bytes(img)


def _make_character_face() -> bytes:
    """Purple body with equal-luminance red eyes and a white smile on transparent bg."""
    img = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Body luma = 0.299*120 + 0.587*40 + 0.114*140 = 75.32
    draw.ellipse((12, 12, 116, 116), fill=(120, 40, 140, 255))
    # Eyes luma = 0.299*220 + 0.587*16 + 0.114*0 = 75.17 (matches body luma)
    draw.ellipse((34, 40, 54, 60), fill=(220, 16, 0, 255))
    draw.ellipse((74, 40, 94, 60), fill=(220, 16, 0, 255))
    # White smile luma = 255.0
    draw.rounded_rectangle((38, 76, 90, 96), radius=8, fill=(255, 255, 255, 255))
    return _png_bytes(img)


def _make_highres_character(
    size: int = 768,
    *,
    blur_radius: float = 2.0,
    opaque: bool = False,
) -> bytes:
    """High-res colored character with hat, eyes, shirt, and belt (soft JPEG edges)."""
    bg = (240, 240, 240, 255 if opaque else 0)
    img = Image.new("RGBA", (size, size), bg)
    draw = ImageDraw.Draw(img)
    s = size / 256.0
    # Dark blue hat
    draw.polygon([(70 * s, 78 * s), (186 * s, 78 * s), (128 * s, 18 * s)], fill=(30, 40, 100, 255))
    # Mid-tone warm head (darker than luma 128 to exercise relative fallback)
    draw.ellipse((78 * s, 70 * s, 178 * s, 165 * s), fill=(140, 105, 80, 255))
    # Dark eyes
    draw.ellipse((98 * s, 102 * s, 118 * s, 122 * s), fill=(30, 25, 25, 255))
    draw.ellipse((138 * s, 102 * s, 158 * s, 122 * s), fill=(30, 25, 25, 255))
    # Contrasting green shirt and dark red belt
    draw.rectangle((72 * s, 162 * s, 184 * s, 238 * s), fill=(40, 120, 60, 255))
    draw.rectangle((72 * s, 200 * s, 184 * s, 214 * s), fill=(120, 35, 35, 255))

    rgb = img.convert("RGB").filter(ImageFilter.GaussianBlur(blur_radius))
    jpg_buf = io.BytesIO()
    rgb.save(jpg_buf, format="JPEG", quality=85)
    if opaque:
        return jpg_buf.getvalue()
    with Image.open(io.BytesIO(jpg_buf.getvalue())) as decoded:
        rgba = decoded.convert("RGBA")
        rgba.putalpha(img.split()[3])
        return _png_bytes(rgba)


def _make_adjacent_two_color_silhouette() -> bytes:
    """128x128 silhouette split into two adjacent color regions (larger left, smaller right)."""
    img = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Larger red left region (56x89 px) and smaller blue right region (33x89 px) sharing x=75|76.
    draw.rectangle((20, 20, 75, 108), fill=(220, 40, 40, 255))
    draw.rectangle((76, 20, 108, 108), fill=(35, 95, 225, 255))
    return _png_bytes(img)


def _make_irregular_outlined_character(
    size: int = 512,
    base_border: int = 14,
) -> bytes:
    """High-res violet figure with an irregular >=14px black outline, red eyes, and white mouth."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    cx = cy = size * 0.5
    outer_pts: list[tuple[float, float]] = []
    inner_pts: list[tuple[float, float]] = []
    steps = 180
    for i in range(steps):
        theta = (2.0 * math.pi * i) / steps
        r_outer = 208.0 + 6.0 * math.sin(7.0 * theta) + 4.0 * math.cos(11.0 * theta)
        thickness = float(base_border) + 4.0 * (0.5 + 0.5 * math.sin(5.0 * theta))
        r_inner = r_outer - thickness
        outer_pts.append((cx + r_outer * math.cos(theta), cy + r_outer * math.sin(theta)))
        inner_pts.append((cx + r_inner * math.cos(theta), cy + r_inner * math.sin(theta)))
    draw.polygon(outer_pts, fill=(0, 0, 0, 255))
    draw.polygon(inner_pts, fill=(120, 40, 140, 255))
    draw.ellipse((140, 160, 210, 230), fill=(220, 20, 20, 255))
    draw.ellipse((302, 160, 372, 230), fill=(220, 20, 20, 255))
    draw.rounded_rectangle((160, 300, 352, 370), radius=24, fill=(255, 255, 255, 255))
    return _png_bytes(img)


def _bounds_intersection_area(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    ox = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    oy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return ox * oy


def _make_outlined_highres_character(
    size: int = 512,
    border_width: int = 10,
) -> bytes:
    """High-res purple character with a thick black outline, red eyes, and white mouth."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse(
        (48, 48, size - 48, size - 48),
        fill=(120, 40, 140, 255),
        outline=(0, 0, 0, 255),
        width=border_width,
    )
    draw.ellipse((140, 160, 210, 230), fill=(220, 20, 20, 255))
    draw.ellipse((302, 160, 372, 230), fill=(220, 20, 20, 255))
    draw.rounded_rectangle((160, 300, 352, 370), radius=24, fill=(255, 255, 255, 255))
    return _png_bytes(img)


def _subpath_bounds(d_attr: str) -> list[tuple[float, float, float, float]]:
    """Return (min_x, min_y, max_x, max_y) for each M...Z subpath in an SVG path."""
    bounds: list[tuple[float, float, float, float]] = []
    for seg in d_attr.split("M")[1:]:
        cleaned = seg.replace("Z", "")
        xs: list[float] = []
        ys: list[float] = []
        for token in cleaned.split("L"):
            parts = token.strip().split()
            if len(parts) == 2:
                xs.append(float(parts[0]))
                ys.append(float(parts[1]))
        if xs and ys:
            bounds.append((min(xs), min(ys), max(xs), max(ys)))
    return bounds


class _SpyBgRemover:
    def __init__(self, output: Image.Image | None = None) -> None:
        self.calls = 0
        self._output = output

    def remove_background(self, image: Image.Image) -> Image.Image:
        self.calls += 1
        return self._output if self._output is not None else image


class TestRasterToSvgVectorizer(unittest.TestCase):
    def test_implements_port(self) -> None:
        vectorizer = RasterToSvgVectorizer()
        self.assertIsInstance(vectorizer, SvgVectorizerPort)

    def test_mono_icon_hole_viewbox_and_current_color(self) -> None:
        vectorizer = RasterToSvgVectorizer()
        cfg = SvgGenConfig(
            mode=SvgMode.MONO_ICON,
            remove_bg=False,
            viewbox_preset=SvgViewBoxPreset.ICON_24,
            use_current_color=True,
            simplify_tolerance=0.5,
        )
        res = vectorizer.vectorize(_make_square_with_hole(), cfg)

        self.assertEqual(res.viewbox, "0 0 24 24")
        self.assertGreater(res.path_count, 0)
        self.assertEqual(res.byte_size, len(res.svg_content.encode("utf-8")))
        self.assertEqual(res.mode, SvgMode.MONO_ICON)
        self.assertEqual(res.detected_colors, ())
        self.assertIn("currentColor", res.svg_content)

        root = ET.fromstring(res.svg_content)
        self.assertEqual(root.tag, f"{SVG_NS}svg")
        self.assertEqual(root.attrib.get("viewBox"), "0 0 24 24")
        paths = root.findall(f"{SVG_NS}path")
        self.assertEqual(len(paths), res.path_count)
        self.assertEqual(paths[0].attrib.get("fill"), "currentColor")
        self.assertEqual(paths[0].attrib.get("fill-rule"), "evenodd")
        # Outer square + inner hole means at least two Move commands.
        self.assertGreaterEqual(paths[0].attrib.get("d", "").count("M"), 2)

    def test_multicolor_auto_detects_three_colors_and_groups(self) -> None:
        vectorizer = RasterToSvgVectorizer()
        cfg = SvgGenConfig(
            mode=SvgMode.MULTICOLOR,
            remove_bg=False,
            color_count=None,
            use_css_vars=False,
            viewbox_preset=SvgViewBoxPreset.ICON_32,
            simplify_tolerance=0.5,
        )
        res = vectorizer.vectorize(_make_three_color_logo(), cfg)

        self.assertEqual(res.viewbox, "0 0 32 32")
        self.assertEqual(len(res.detected_colors), 3)
        self.assertGreater(res.path_count, 0)

        root = ET.fromstring(res.svg_content)
        self.assertEqual(root.attrib.get("viewBox"), "0 0 32 32")
        groups = root.findall(f"{SVG_NS}g")
        self.assertEqual(len(groups), 3)
        for idx, group in enumerate(groups):
            self.assertEqual(group.attrib.get("data-color-id"), str(idx))
            self.assertEqual(group.attrib.get("fill"), res.detected_colors[idx])

    def test_multicolor_css_vars_output(self) -> None:
        vectorizer = RasterToSvgVectorizer()
        cfg = SvgGenConfig(
            mode=SvgMode.MULTICOLOR,
            remove_bg=False,
            color_count=3,
            use_css_vars=True,
            viewbox_preset=SvgViewBoxPreset.ICON_64,
        )
        res = vectorizer.vectorize(_make_three_color_logo(), cfg)

        self.assertEqual(res.viewbox, "0 0 64 64")
        self.assertEqual(len(res.detected_colors), 3)
        root = ET.fromstring(res.svg_content)
        groups = root.findall(f"{SVG_NS}g")
        self.assertEqual(len(groups), 3)
        for idx, group in enumerate(groups):
            expected = f"var(--icon-c{idx + 1}, {res.detected_colors[idx]})"
            self.assertEqual(group.attrib.get("fill"), expected)

    def test_outline_mode_and_original_viewbox(self) -> None:
        vectorizer = RasterToSvgVectorizer()
        cfg = SvgGenConfig(
            mode=SvgMode.OUTLINE,
            remove_bg=False,
            stroke_width=2.5,
            use_current_color=True,
            viewbox_preset=SvgViewBoxPreset.ORIGINAL,
        )
        res = vectorizer.vectorize(_make_simple_icon(), cfg)

        self.assertEqual(res.viewbox, "0 0 80 60")
        self.assertGreater(res.path_count, 0)
        root = ET.fromstring(res.svg_content)
        path = root.find(f"{SVG_NS}path")
        self.assertIsNotNone(path)
        assert path is not None
        self.assertEqual(path.attrib.get("fill"), "none")
        self.assertEqual(path.attrib.get("stroke"), "currentColor")
        self.assertEqual(path.attrib.get("stroke-linecap"), "round")
        self.assertEqual(path.attrib.get("stroke-linejoin"), "round")
        self.assertEqual(path.attrib.get("stroke-width"), "2.5")

    def test_lazy_bg_remover_invocation_without_downloads(self) -> None:
        spy = _SpyBgRemover()
        vectorizer = RasterToSvgVectorizer(bg_remover=spy)
        data = _make_simple_icon()

        vectorizer.vectorize(data, SvgGenConfig(remove_bg=False))
        self.assertEqual(spy.calls, 0)

        res = vectorizer.vectorize(data, SvgGenConfig(remove_bg=True))
        self.assertEqual(spy.calls, 1)
        self.assertEqual(res.backend_used, "rembg+cpu-contour")
        self.assertGreater(res.path_count, 0)

    def test_invalid_image_bytes_raises_validation_error(self) -> None:
        vectorizer = RasterToSvgVectorizer()
        with self.assertRaises(ProValidationError):
            vectorizer.vectorize(b"", SvgGenConfig())
        with self.assertRaises(ProValidationError):
            vectorizer.vectorize(b"not-an-image", SvgGenConfig())

    def test_interior_silhouette_has_no_holes(self) -> None:
        vectorizer = RasterToSvgVectorizer()
        cfg = SvgGenConfig(
            mode=SvgMode.MONO_ICON,
            remove_bg=False,
            interior_mode=SvgInteriorMode.SILHOUETTE,
            viewbox_preset=SvgViewBoxPreset.ORIGINAL,
            simplify_tolerance=0.5,
        )
        res = vectorizer.vectorize(_make_character_face(), cfg)
        root = ET.fromstring(res.svg_content)
        path = root.find(f"{SVG_NS}path")
        self.assertIsNotNone(path)
        assert path is not None
        self.assertEqual(path.attrib.get("d", "").count("M"), 1)

    def test_interior_luma_cutout_mono_and_outline(self) -> None:
        vectorizer = RasterToSvgVectorizer()
        image = _make_character_face()

        mono_cfg = SvgGenConfig(
            mode=SvgMode.MONO_ICON,
            remove_bg=False,
            interior_mode=SvgInteriorMode.LUMA_CUTOUT,
            detail_threshold=0.50,
            viewbox_preset=SvgViewBoxPreset.ORIGINAL,
            simplify_tolerance=0.5,
        )
        mono_res = vectorizer.vectorize(image, mono_cfg)
        mono_path = ET.fromstring(mono_res.svg_content).find(f"{SVG_NS}path")
        self.assertIsNotNone(mono_path)
        assert mono_path is not None
        self.assertEqual(mono_path.attrib.get("fill-rule"), "evenodd")
        # Outer silhouette + white smile hole only (red eyes match body luminance).
        self.assertEqual(mono_path.attrib.get("d", "").count("M"), 2)

        outline_cfg = SvgGenConfig(
            mode=SvgMode.OUTLINE,
            remove_bg=False,
            interior_mode=SvgInteriorMode.LUMA_CUTOUT,
            detail_threshold=0.50,
            viewbox_preset=SvgViewBoxPreset.ORIGINAL,
            simplify_tolerance=0.5,
        )
        outline_res = vectorizer.vectorize(image, outline_cfg)
        outline_path = ET.fromstring(outline_res.svg_content).find(f"{SVG_NS}path")
        self.assertIsNotNone(outline_path)
        assert outline_path is not None
        self.assertEqual(outline_path.attrib.get("fill"), "none")
        self.assertEqual(outline_path.attrib.get("stroke"), "currentColor")
        self.assertEqual(outline_path.attrib.get("d", "").count("M"), 2)

    def test_interior_color_edges_detects_red_eyes_and_smile(self) -> None:
        vectorizer = RasterToSvgVectorizer()
        image = _make_character_face()

        mono_cfg = SvgGenConfig(
            mode=SvgMode.MONO_ICON,
            remove_bg=False,
            interior_mode=SvgInteriorMode.COLOR_EDGES,
            detail_threshold=0.50,
            cutout_width_px=2.0,
            viewbox_preset=SvgViewBoxPreset.ORIGINAL,
            simplify_tolerance=0.5,
        )
        mono_res = vectorizer.vectorize(image, mono_cfg)
        mono_path = ET.fromstring(mono_res.svg_content).find(f"{SVG_NS}path")
        self.assertIsNotNone(mono_path)
        assert mono_path is not None
        self.assertEqual(mono_path.attrib.get("fill-rule"), "evenodd")
        # Outer contour + at least 3 interior cutouts (left eye, right eye, smile).
        self.assertGreaterEqual(mono_path.attrib.get("d", "").count("M"), 4)

        outline_cfg = SvgGenConfig(
            mode=SvgMode.OUTLINE,
            remove_bg=False,
            interior_mode=SvgInteriorMode.COLOR_EDGES,
            detail_threshold=0.50,
            cutout_width_px=2.0,
            viewbox_preset=SvgViewBoxPreset.ORIGINAL,
            simplify_tolerance=0.5,
        )
        outline_res = vectorizer.vectorize(image, outline_cfg)
        outline_path = ET.fromstring(outline_res.svg_content).find(f"{SVG_NS}path")
        self.assertIsNotNone(outline_path)
        assert outline_path is not None
        self.assertEqual(outline_path.attrib.get("fill"), "none")
        self.assertEqual(outline_path.attrib.get("stroke"), "currentColor")
        self.assertGreaterEqual(outline_path.attrib.get("d", "").count("M"), 4)

    def test_multicolor_ignores_interior_mode(self) -> None:
        vectorizer = RasterToSvgVectorizer()
        logo = _make_three_color_logo()
        baseline = vectorizer.vectorize(
            logo,
            SvgGenConfig(
                mode=SvgMode.MULTICOLOR,
                remove_bg=False,
                interior_mode=SvgInteriorMode.SILHOUETTE,
            ),
        )
        for interior in (SvgInteriorMode.LUMA_CUTOUT, SvgInteriorMode.COLOR_EDGES):
            with self.subTest(interior_mode=interior.value):
                res = vectorizer.vectorize(
                    logo,
                    SvgGenConfig(
                        mode=SvgMode.MULTICOLOR,
                        remove_bg=False,
                        interior_mode=interior,
                        detail_threshold=0.80,
                        cutout_width_px=4.0,
                    ),
                )
                self.assertEqual(res.svg_content, baseline.svg_content)

    def test_highres_character_interior_details_survive_simplification(self) -> None:
        vectorizer = RasterToSvgVectorizer()
        for label, image_bytes in (
            ("rgba_soft_768", _make_highres_character(768, blur_radius=2.0, opaque=False)),
            ("jpeg_opaque_768", _make_highres_character(768, blur_radius=2.0, opaque=True)),
        ):
            with self.subTest(case=label):
                mono_sil = vectorizer.vectorize(
                    image_bytes,
                    SvgGenConfig(
                        mode=SvgMode.MONO_ICON,
                        remove_bg=False,
                        interior_mode=SvgInteriorMode.SILHOUETTE,
                        simplify_tolerance=5.0,
                        viewbox_preset=SvgViewBoxPreset.ICON_24,
                    ),
                )
                mono_luma = vectorizer.vectorize(
                    image_bytes,
                    SvgGenConfig(
                        mode=SvgMode.MONO_ICON,
                        remove_bg=False,
                        interior_mode=SvgInteriorMode.LUMA_CUTOUT,
                        detail_threshold=0.50,
                        simplify_tolerance=5.0,
                        viewbox_preset=SvgViewBoxPreset.ICON_24,
                    ),
                )
                mono_edges = vectorizer.vectorize(
                    image_bytes,
                    SvgGenConfig(
                        mode=SvgMode.MONO_ICON,
                        remove_bg=False,
                        interior_mode=SvgInteriorMode.COLOR_EDGES,
                        detail_threshold=0.50,
                        cutout_width_px=2.0,
                        simplify_tolerance=5.0,
                        viewbox_preset=SvgViewBoxPreset.ICON_24,
                    ),
                )

                self.assertNotEqual(mono_luma.svg_content, mono_sil.svg_content)
                self.assertNotEqual(mono_edges.svg_content, mono_sil.svg_content)

                for res in (mono_luma, mono_edges):
                    path = ET.fromstring(res.svg_content).find(f"{SVG_NS}path")
                    self.assertIsNotNone(path)
                    assert path is not None
                    self.assertEqual(path.attrib.get("fill-rule"), "evenodd")
                    self.assertGreater(path.attrib.get("d", "").count("M"), 1)

                outline_sil = vectorizer.vectorize(
                    image_bytes,
                    SvgGenConfig(
                        mode=SvgMode.OUTLINE,
                        remove_bg=False,
                        interior_mode=SvgInteriorMode.SILHOUETTE,
                        simplify_tolerance=5.0,
                        viewbox_preset=SvgViewBoxPreset.ICON_24,
                    ),
                )
                outline_edges = vectorizer.vectorize(
                    image_bytes,
                    SvgGenConfig(
                        mode=SvgMode.OUTLINE,
                        remove_bg=False,
                        interior_mode=SvgInteriorMode.COLOR_EDGES,
                        detail_threshold=0.50,
                        cutout_width_px=2.0,
                        simplify_tolerance=5.0,
                        viewbox_preset=SvgViewBoxPreset.ICON_24,
                    ),
                )
                sil_path = ET.fromstring(outline_sil.svg_content).find(f"{SVG_NS}path")
                edges_path = ET.fromstring(outline_edges.svg_content).find(f"{SVG_NS}path")
                self.assertIsNotNone(sil_path)
                self.assertIsNotNone(edges_path)
                assert sil_path is not None and edges_path is not None
                self.assertGreater(
                    edges_path.attrib.get("d", "").count("M"),
                    sil_path.attrib.get("d", "").count("M"),
                )

    def test_color_edges_thick_black_outline_no_double_border(self) -> None:
        vectorizer = RasterToSvgVectorizer()
        image = _make_outlined_highres_character(size=512, border_width=10)
        outer_min, outer_max = 48.0, 464.0
        perimeter_margin = 20.0

        for detail_threshold in (0.50, 0.80):
            with self.subTest(mode="mono_icon", detail_threshold=detail_threshold):
                res = vectorizer.vectorize(
                    image,
                    SvgGenConfig(
                        mode=SvgMode.MONO_ICON,
                        remove_bg=False,
                        interior_mode=SvgInteriorMode.COLOR_EDGES,
                        detail_threshold=detail_threshold,
                        cutout_width_px=2.0,
                        viewbox_preset=SvgViewBoxPreset.ORIGINAL,
                        simplify_tolerance=1.0,
                    ),
                )
                path = ET.fromstring(res.svg_content).find(f"{SVG_NS}path")
                self.assertIsNotNone(path)
                assert path is not None
                self.assertEqual(path.attrib.get("fill-rule"), "evenodd")
                d_attr = path.attrib.get("d", "")
                self.assertGreater(d_attr.count("M"), 1)

                bounds = _subpath_bounds(d_attr)
                outer_like = [
                    b
                    for b in bounds
                    if b[0] < outer_min + perimeter_margin
                    or b[1] < outer_min + perimeter_margin
                    or b[2] > outer_max - perimeter_margin
                    or b[3] > outer_max - perimeter_margin
                ]
                # Only the single outer silhouette contour may sit near the perimeter.
                self.assertEqual(len(outer_like), 1, f"Unexpected perimeter subpaths: {outer_like}")

                interior = [b for b in bounds if b not in outer_like]
                # Left eye, right eye, and white mouth must produce interior cutouts.
                self.assertTrue(any(b[0] <= 175 <= b[2] and b[1] <= 195 <= b[3] for b in interior))
                self.assertTrue(any(b[0] <= 337 <= b[2] and b[1] <= 195 <= b[3] for b in interior))
                self.assertTrue(any(b[0] <= 256 <= b[2] and b[1] <= 335 <= b[3] for b in interior))

            with self.subTest(mode="outline", detail_threshold=detail_threshold):
                res = vectorizer.vectorize(
                    image,
                    SvgGenConfig(
                        mode=SvgMode.OUTLINE,
                        remove_bg=False,
                        interior_mode=SvgInteriorMode.COLOR_EDGES,
                        detail_threshold=detail_threshold,
                        cutout_width_px=2.0,
                        viewbox_preset=SvgViewBoxPreset.ORIGINAL,
                        simplify_tolerance=1.0,
                    ),
                )
                path = ET.fromstring(res.svg_content).find(f"{SVG_NS}path")
                self.assertIsNotNone(path)
                assert path is not None
                d_attr = path.attrib.get("d", "")
                bounds = _subpath_bounds(d_attr)
                outer_like = [
                    b
                    for b in bounds
                    if b[0] < outer_min + perimeter_margin
                    or b[1] < outer_min + perimeter_margin
                    or b[2] > outer_max - perimeter_margin
                    or b[3] > outer_max - perimeter_margin
                ]
                self.assertEqual(len(outer_like), 1, f"Unexpected perimeter outlines: {outer_like}")
                self.assertGreaterEqual(len(bounds), 4)

    def test_multicolor_trapping_overlaps_boundary_within_silhouette(self) -> None:
        vectorizer = RasterToSvgVectorizer()
        cfg = SvgGenConfig(
            mode=SvgMode.MULTICOLOR,
            remove_bg=False,
            color_count=2,
            use_css_vars=False,
            viewbox_preset=SvgViewBoxPreset.ORIGINAL,
            simplify_tolerance=0.5,
        )
        res = vectorizer.vectorize(_make_adjacent_two_color_silhouette(), cfg)

        self.assertEqual(len(res.detected_colors), 2)
        root = ET.fromstring(res.svg_content)
        groups = root.findall(f"{SVG_NS}g")
        self.assertEqual(len(groups), 2)
        self.assertEqual([g.attrib.get("data-color-id") for g in groups], ["0", "1"])

        lower_path = groups[0].find(f"{SVG_NS}path")
        upper_path = groups[1].find(f"{SVG_NS}path")
        self.assertIsNotNone(lower_path)
        self.assertIsNotNone(upper_path)
        assert lower_path is not None and upper_path is not None

        lower_bounds = _subpath_bounds(lower_path.attrib.get("d", ""))
        upper_bounds = _subpath_bounds(upper_path.attrib.get("d", ""))
        self.assertEqual(len(lower_bounds), 1)
        self.assertEqual(len(upper_bounds), 1)
        lb = lower_bounds[0]
        ub = upper_bounds[0]

        # Lower layer must trap slightly under upper layer across the shared seam.
        self.assertGreater(_bounds_intersection_area(lb, ub), 0.0)
        # Lower layer must never protrude outside outer_silhouette (20..108, 20..108).
        self.assertGreaterEqual(lb[0], 20.0)
        self.assertGreaterEqual(lb[1], 20.0)
        self.assertLessEqual(lb[2], 108.0)
        self.assertLessEqual(lb[3], 108.0)

    def test_color_edges_irregular_14px_black_outline_no_double_border(self) -> None:
        vectorizer = RasterToSvgVectorizer()
        image = _make_irregular_outlined_character(size=512, base_border=14)
        outer_min, outer_max = 38.0, 474.0
        perimeter_margin = 26.0

        for detail_threshold in (0.50, 0.80):
            with self.subTest(mode="mono_icon", detail_threshold=detail_threshold):
                res = vectorizer.vectorize(
                    image,
                    SvgGenConfig(
                        mode=SvgMode.MONO_ICON,
                        remove_bg=False,
                        interior_mode=SvgInteriorMode.COLOR_EDGES,
                        detail_threshold=detail_threshold,
                        cutout_width_px=2.0,
                        viewbox_preset=SvgViewBoxPreset.ORIGINAL,
                        simplify_tolerance=1.0,
                    ),
                )
                path = ET.fromstring(res.svg_content).find(f"{SVG_NS}path")
                self.assertIsNotNone(path)
                assert path is not None
                self.assertEqual(path.attrib.get("fill-rule"), "evenodd")
                d_attr = path.attrib.get("d", "")
                bounds = _subpath_bounds(d_attr)
                outer_like = [
                    b
                    for b in bounds
                    if b[0] < outer_min + perimeter_margin
                    or b[1] < outer_min + perimeter_margin
                    or b[2] > outer_max - perimeter_margin
                    or b[3] > outer_max - perimeter_margin
                ]
                self.assertEqual(len(outer_like), 1, f"Unexpected perimeter subpaths: {outer_like}")
                interior = [b for b in bounds if b not in outer_like]
                self.assertTrue(any(b[0] <= 175 <= b[2] and b[1] <= 195 <= b[3] for b in interior))
                self.assertTrue(any(b[0] <= 337 <= b[2] and b[1] <= 195 <= b[3] for b in interior))
                self.assertTrue(any(b[0] <= 256 <= b[2] and b[1] <= 335 <= b[3] for b in interior))

            with self.subTest(mode="outline", detail_threshold=detail_threshold):
                res = vectorizer.vectorize(
                    image,
                    SvgGenConfig(
                        mode=SvgMode.OUTLINE,
                        remove_bg=False,
                        interior_mode=SvgInteriorMode.COLOR_EDGES,
                        detail_threshold=detail_threshold,
                        cutout_width_px=2.0,
                        viewbox_preset=SvgViewBoxPreset.ORIGINAL,
                        simplify_tolerance=1.0,
                    ),
                )
                path = ET.fromstring(res.svg_content).find(f"{SVG_NS}path")
                self.assertIsNotNone(path)
                assert path is not None
                bounds = _subpath_bounds(path.attrib.get("d", ""))
                outer_like = [
                    b
                    for b in bounds
                    if b[0] < outer_min + perimeter_margin
                    or b[1] < outer_min + perimeter_margin
                    or b[2] > outer_max - perimeter_margin
                    or b[3] > outer_max - perimeter_margin
                ]
                self.assertEqual(len(outer_like), 1, f"Unexpected perimeter outlines: {outer_like}")
                self.assertGreaterEqual(len(bounds), 4)

    def test_ast_isolation_on_unit_test_file(self) -> None:
        test_path = REPO_ROOT / "tests" / "test_svg_gen_engine.py"
        tree = ast.parse(test_path.read_text(encoding="utf-8"), filename=str(test_path))
        violations: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".", 1)[0] in FORBIDDEN_IMPORTS:
                        violations.append(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".", 1)[0] in FORBIDDEN_IMPORTS:
                    violations.append(node.module)
        self.assertEqual(violations, [])


if __name__ == "__main__":
    unittest.main()
