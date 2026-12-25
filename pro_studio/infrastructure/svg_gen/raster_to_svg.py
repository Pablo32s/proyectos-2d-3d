"""CPU-only raster-to-SVG vectorizer adapter implementing SvgVectorizerPort."""

from __future__ import annotations

import io
import math
from typing import Any

import cv2
import numpy as np
from PIL import Image, UnidentifiedImageError

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.svg_gen import (
    MAX_COLOR_COUNT,
    MIN_COLOR_COUNT,
    SvgGenConfig,
    SvgGenResult,
    SvgInteriorMode,
    SvgMode,
)
from pro_studio.infrastructure.svg_gen.interior_details import (
    apply_interior_cutouts,
    bounded_hole_simplify_tolerance,
    extract_interior_outline_contours,
)
from pro_studio.infrastructure.svg_gen.svg_optimizer import (
    Contour,
    SvgOptimizer,
    SvgPathData,
)

_COLOR_MERGE_DISTANCE = 25.0
_MIN_COLOR_AREA_RATIO = 0.005
_BG_DISTANCE_THRESHOLD = 20.0
_ALPHA_OPAQUE_CHECK = 250
_MULTICOLOR_TRAP_MIN_PX = 1.5
_MULTICOLOR_TRAP_SIZE_RATIO = 0.005
_MAX_UNIQUE_FOR_DIRECT_CLUSTER = 4096


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    r = max(0, min(255, int(rgb[0])))
    g = max(0, min(255, int(rgb[1])))
    b = max(0, min(255, int(rgb[2])))
    return f"#{r:02X}{g:02X}{b:02X}"


def _decode_rgba(image_bytes: bytes) -> Image.Image:
    if not image_bytes:
        raise ProValidationError("Image data must not be empty.")
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            return img.convert("RGBA")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ProValidationError("Invalid or unsupported image data.") from exc


def _build_foreground_mask(rgba: np.ndarray, config: SvgGenConfig) -> np.ndarray:
    alpha = rgba[:, :, 3]
    if bool(np.any(alpha < _ALPHA_OPAQUE_CHECK)):
        mask = alpha >= config.threshold
    else:
        rgb = rgba[:, :, :3].astype(np.float32)
        luma = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
        mask = luma < config.threshold
    return ~mask if config.invert else mask


def _build_multicolor_visible_mask(rgba: np.ndarray, config: SvgGenConfig) -> np.ndarray:
    alpha = rgba[:, :, 3]
    if bool(np.any(alpha < _ALPHA_OPAQUE_CHECK)):
        mask = alpha >= config.threshold
    else:
        rgb = rgba[:, :, :3]
        h, w = rgb.shape[:2]
        corners = np.array(
            [rgb[0, 0], rgb[0, w - 1], rgb[h - 1, 0], rgb[h - 1, w - 1]],
            dtype=np.float32,
        )
        bg = np.median(corners, axis=0)
        dist = np.linalg.norm(rgb.astype(np.float32) - bg, axis=2)
        mask = dist > _BG_DISTANCE_THRESHOLD
        if not bool(np.any(mask)):
            mask = np.ones((h, w), dtype=bool)
    return ~mask if config.invert else mask


def _preclean_visible_rgb(rgb: np.ndarray, visible: np.ndarray) -> np.ndarray:
    """Apply a 3x3 median filter on interior foreground pixels without edge halos."""
    median = cv2.medianBlur(rgb, 3)
    interior = cv2.erode(
        visible.astype(np.uint8),
        np.ones((3, 3), dtype=np.uint8),
        iterations=1,
    ).astype(bool)
    cleaned = rgb.copy()
    cleaned[interior] = median[interior]
    return cleaned


def _quantize_pixels_pillow(pixels: np.ndarray, color_count: int) -> list[tuple[int, int, int]]:
    """Quantize an (M, 3) uint8 pixel array to up to color_count RGB tuples."""
    unique = np.unique(pixels, axis=0)
    if len(unique) <= color_count:
        return [(int(c[0]), int(c[1]), int(c[2])) for c in unique]

    count = len(pixels)
    width = min(count, 256)
    height = math.ceil(count / width)
    padded = np.zeros((width * height, 3), dtype=np.uint8)
    padded[:count] = pixels
    if count < len(padded):
        padded[count:] = pixels[0]

    strip = Image.fromarray(padded.reshape((height, width, 3)), mode="RGB")
    quantized = strip.quantize(colors=color_count, method=Image.Quantize.MEDIANCUT)
    raw_palette = quantized.getpalette() or []
    counts = quantized.getcolors(maxcolors=color_count + 16) or []
    counts.sort(key=lambda item: item[0], reverse=True)

    result: list[tuple[int, int, int]] = []
    for _, idx in counts[:color_count]:
        base = idx * 3
        if base + 2 < len(raw_palette):
            result.append(
                (int(raw_palette[base]), int(raw_palette[base + 1]), int(raw_palette[base + 2]))
            )
    return result


def _detect_auto_palette(fg_pixels: np.ndarray) -> list[tuple[int, int, int]]:
    """Auto-detect dominant flat colors by merging clusters within RGB distance < 25."""
    total = len(fg_pixels)
    if total == 0:
        return []

    unique_colors, counts = np.unique(fg_pixels, axis=0, return_counts=True)
    if len(unique_colors) > _MAX_UNIQUE_FOR_DIRECT_CLUSTER:
        # Collapse near-identical anti-aliasing shades before clustering.
        coarse = (fg_pixels // 8) * 8 + 4
        unique_colors, counts = np.unique(coarse, axis=0, return_counts=True)

    order = np.argsort(-counts)
    clusters: list[list[Any]] = []
    for idx in order:
        color = unique_colors[idx].astype(np.float64)
        count = int(counts[idx])
        merged = False
        for cluster in clusters:
            centroid = cluster[0] / cluster[1]
            if float(np.linalg.norm(color - centroid)) < _COLOR_MERGE_DISTANCE:
                cluster[0] = cluster[0] + color * count
                cluster[1] += count
                merged = True
                break
        if not merged:
            clusters.append([color * count, count])

    clusters.sort(key=lambda item: item[1], reverse=True)
    min_count = total * _MIN_COLOR_AREA_RATIO
    kept = [c for c in clusters if c[1] >= min_count]

    if len(kept) < MIN_COLOR_COUNT and len(clusters) >= MIN_COLOR_COUNT:
        kept = clusters[:MIN_COLOR_COUNT]
    elif not kept:
        kept = clusters[:1]

    kept = kept[:MAX_COLOR_COUNT]
    palette: list[tuple[int, int, int]] = []
    for weighted_sum, count in kept:
        centroid = weighted_sum / count
        palette.append(
            (
                int(round(float(centroid[0]))),
                int(round(float(centroid[1]))),
                int(round(float(centroid[2]))),
            )
        )
    return palette


def _select_palette(
    fg_pixels: np.ndarray,
    color_count: int | None,
) -> list[tuple[int, int, int]]:
    if len(fg_pixels) == 0:
        return []
    if color_count is None:
        return _detect_auto_palette(fg_pixels)
    return _quantize_pixels_pillow(fg_pixels, color_count)


def _compute_trap_px(image_shape: tuple[int, int]) -> float:
    """Compute slight trapping overlap radius in pixels for lower multicolor layers."""
    height, width = image_shape
    return max(_MULTICOLOR_TRAP_MIN_PX, max(width, height) * _MULTICOLOR_TRAP_SIZE_RATIO)


def _trap_layer_mask(
    layer_mask: np.ndarray,
    outer_silhouette: np.ndarray,
    trap_px: float,
) -> np.ndarray:
    """Expand a lower color layer using a miter-like square kernel clipped to outer_silhouette."""
    if trap_px <= 0.0 or not bool(np.any(layer_mask)):
        return layer_mask & outer_silhouette
    radius = max(1, int(round(trap_px)))
    ksize = radius * 2 + 1
    kernel = np.ones((ksize, ksize), dtype=np.uint8)
    dilated = cv2.dilate(layer_mask.astype(np.uint8), kernel, iterations=1).astype(bool)
    return dilated & outer_silhouette


def _contour_to_points(
    raw_contour: np.ndarray,
    simplify_tolerance: float,
) -> Contour | None:
    contour = raw_contour
    if simplify_tolerance > 0.0:
        contour = cv2.approxPolyDP(contour, epsilon=simplify_tolerance, closed=True)
    pts = contour.reshape(-1, 2)
    if len(pts) < 3:
        return None
    # Subtract 1.0 to remove the 1px zero border padding used before findContours.
    return tuple((float(p[0]) - 1.0, float(p[1]) - 1.0) for p in pts)


def _extract_mask_contours(
    mask: np.ndarray,
    simplify_tolerance: float,
    min_area_px: int,
    *,
    retrieval_mode: int = cv2.RETR_CCOMP,
    hole_simplify_tolerance: float | None = None,
) -> list[Contour]:
    if not bool(np.any(mask)):
        return []
    padded = np.pad(mask.astype(np.uint8) * 255, 1, mode="constant", constant_values=0)
    raw_contours, hierarchy = cv2.findContours(
        padded,
        retrieval_mode,
        cv2.CHAIN_APPROX_SIMPLE,
    )
    if not raw_contours or hierarchy is None:
        return []

    hier = hierarchy[0]
    extracted: list[Contour] = []
    eff_hole_tol = (
        simplify_tolerance
        if hole_simplify_tolerance is None
        else min(simplify_tolerance, hole_simplify_tolerance)
    )

    if retrieval_mode == cv2.RETR_TREE:
        for idx, raw in enumerate(raw_contours):
            if abs(cv2.contourArea(raw)) < min_area_px:
                continue
            tol = simplify_tolerance if hier[idx][3] == -1 else eff_hole_tol
            pts = _contour_to_points(raw, tol)
            if pts is not None:
                extracted.append(pts)
        return extracted

    for idx, raw in enumerate(raw_contours):
        if hier[idx][3] != -1:
            continue
        if abs(cv2.contourArea(raw)) < min_area_px:
            continue
        outer_pts = _contour_to_points(raw, simplify_tolerance)
        if outer_pts is None:
            continue
        extracted.append(outer_pts)

        child_idx = int(hier[idx][2])
        while child_idx != -1:
            hole_raw = raw_contours[child_idx]
            if abs(cv2.contourArea(hole_raw)) >= min_area_px:
                hole_pts = _contour_to_points(hole_raw, eff_hole_tol)
                if hole_pts is not None:
                    extracted.append(hole_pts)
            child_idx = int(hier[child_idx][0])

    return extracted


class RasterToSvgVectorizer:
    """Converts PNG/JPG/WebP bytes into flat, web-ready SVG markup on CPU."""

    def __init__(
        self,
        bg_remover: Any | None = None,
        optimizer: SvgOptimizer | None = None,
    ) -> None:
        self._bg_remover = bg_remover
        self._optimizer = optimizer or SvgOptimizer()

    def vectorize(self, image_bytes: bytes, config: SvgGenConfig) -> SvgGenResult:
        """Vectorize raster bytes according to config and return an SvgGenResult."""
        image = _decode_rgba(image_bytes)
        backend_used = "cpu-contour"
        warning: str | None = None

        if config.remove_bg and self._bg_remover is not None:
            try:
                image = self._bg_remover.remove_background(image).convert("RGBA")
                backend_used = "rembg+cpu-contour"
            except Exception as exc:
                warning = f"Background removal failed ({exc}); used original image."

        rgba = np.asarray(image, dtype=np.uint8)
        height, width = rgba.shape[:2]

        detected_colors: tuple[str, ...] = ()
        if config.mode == SvgMode.MONO_ICON:
            paths = self._vectorize_mono(rgba, config)
        elif config.mode == SvgMode.OUTLINE:
            paths = self._vectorize_outline(rgba, config)
        else:
            paths, detected_colors = self._vectorize_multicolor(rgba, config)

        optimized = self._optimizer.optimize(paths, width, height, config)
        return SvgGenResult(
            asset_id="",
            filename="",
            svg_content=optimized.svg_content,
            svg_url="",
            viewbox=optimized.viewbox,
            path_count=optimized.path_count,
            byte_size=optimized.byte_size,
            mode=config.mode,
            detected_colors=detected_colors,
            backend_used=backend_used,
            warning=warning,
        )

    def _vectorize_mono(
        self,
        rgba: np.ndarray,
        config: SvgGenConfig,
    ) -> list[SvgPathData]:
        mask = _build_foreground_mask(rgba, config)
        hole_tol: float | None = None
        if config.interior_mode != SvgInteriorMode.SILHOUETTE:
            mask = apply_interior_cutouts(rgba, mask, config)
            hole_tol = bounded_hole_simplify_tolerance(mask.shape, config)
        contours = _extract_mask_contours(
            mask,
            simplify_tolerance=config.simplify_tolerance,
            min_area_px=config.min_area_px,
            retrieval_mode=cv2.RETR_CCOMP,
            hole_simplify_tolerance=hole_tol,
        )
        if not contours:
            return []
        return [
            SvgPathData(
                contours=tuple(contours),
                closed=True,
                fill="#000000",
                fill_rule="evenodd",
            )
        ]

    def _vectorize_outline(
        self,
        rgba: np.ndarray,
        config: SvgGenConfig,
    ) -> list[SvgPathData]:
        mask = _build_foreground_mask(rgba, config)
        contours = _extract_mask_contours(
            mask,
            simplify_tolerance=config.simplify_tolerance,
            min_area_px=config.min_area_px,
            retrieval_mode=cv2.RETR_TREE,
        )
        if config.interior_mode != SvgInteriorMode.SILHOUETTE:
            contours = contours + extract_interior_outline_contours(rgba, mask, config)
        if not contours:
            return []
        return [
            SvgPathData(
                contours=tuple(contours),
                closed=True,
                fill="none",
                stroke="#000000",
                stroke_width=config.stroke_width,
                stroke_linecap="round",
                stroke_linejoin="round",
            )
        ]

    def _vectorize_multicolor(
        self,
        rgba: np.ndarray,
        config: SvgGenConfig,
    ) -> tuple[list[SvgPathData], tuple[str, ...]]:
        visible = _build_multicolor_visible_mask(rgba, config)
        if not bool(np.any(visible)):
            return ([], ())

        cleaned_rgb = _preclean_visible_rgb(rgba[:, :, :3], visible)
        fg_pixels = cleaned_rgb[visible]
        palette = _select_palette(fg_pixels, config.color_count)
        if not palette:
            return ([], ())

        palette_arr = np.array(palette, dtype=np.float32)
        fg_float = fg_pixels.astype(np.float32)
        dists = np.sum((fg_float[:, None, :] - palette_arr[None, :, :]) ** 2, axis=2)
        labels = np.argmin(dists, axis=1)

        label_map = np.full(visible.shape, -1, dtype=np.int32)
        label_map[visible] = labels

        # Sort surviving color layers largest-to-smallest pixel area.
        layer_areas = [
            (idx, int(np.sum(labels == idx)))
            for idx in range(len(palette))
        ]
        layer_areas.sort(key=lambda item: item[1], reverse=True)

        surviving_layers: list[tuple[tuple[int, int, int], np.ndarray]] = []
        for idx, area in layer_areas:
            if area < config.min_area_px:
                continue
            layer_mask = label_map == idx
            if bool(np.any(layer_mask)):
                surviving_layers.append((palette[idx], layer_mask))

        outer_silhouette = np.zeros(visible.shape, dtype=bool)
        for _, layer_mask in surviving_layers:
            outer_silhouette |= layer_mask
        trap_px = _compute_trap_px(visible.shape)

        paths: list[SvgPathData] = []
        detected_colors: list[str] = []
        last_idx = len(surviving_layers) - 1
        for out_idx, (rgb, layer_mask) in enumerate(surviving_layers):
            effective_mask = (
                _trap_layer_mask(layer_mask, outer_silhouette, trap_px)
                if out_idx < last_idx
                else layer_mask
            )
            contours = _extract_mask_contours(
                effective_mask,
                simplify_tolerance=config.simplify_tolerance,
                min_area_px=config.min_area_px,
                retrieval_mode=cv2.RETR_CCOMP,
            )
            if not contours:
                continue
            color_id = len(detected_colors)
            hex_color = _rgb_to_hex(rgb)
            detected_colors.append(hex_color)
            group_fill = (
                f"var(--icon-c{color_id + 1}, {hex_color})"
                if config.use_css_vars
                else hex_color
            )
            paths.append(
                SvgPathData(
                    contours=tuple(contours),
                    closed=True,
                    fill=group_fill,
                    fill_rule="evenodd",
                    group_id=color_id,
                    group_fill=group_fill,
                )
            )

        return (paths, tuple(detected_colors))
