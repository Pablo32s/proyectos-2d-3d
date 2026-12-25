"""Interior detail extraction for mono_icon and outline SVG vectorization."""

from __future__ import annotations

import cv2
import numpy as np

from pro_studio.domain.svg_gen import SvgGenConfig, SvgInteriorMode
from pro_studio.infrastructure.svg_gen.svg_optimizer import Contour

_ALPHA_OPAQUE_CHECK = 250
_SUBJECT_ALPHA_THRESHOLD = 128
_EDGE_CUTOFF_SCALE = 0.30
_SOBEL_STEP_NORMALIZER = 4.0
_REF_IMAGE_DIM = 256.0
_HIGH_RES_MULTISCALE_DIM = 512
_MAX_ERODE_ITERATIONS = 6
_MIN_RELATIVE_LUMA_SPAN = 20.0
_MAX_EXPAND_RADIUS_DIVISOR = 32
_COLOR_EDGE_MARGIN_MIN_PX = 8
_COLOR_EDGE_MARGIN_SIZE_RATIO = 0.032
_COLOR_EDGE_MARGIN_CUTOUT_MULT = 2.2
_COLOR_EDGE_CLIP_MARGIN_RATIO = 0.75
_MIN_FRAGMENT_AREA_RATIO = 0.03
_OUTER_DARK_LUMA_THRESHOLD = 85.0
_OUTER_DARK_SEED_RGB_DIST = 50.0
_MAX_OUTER_DARK_BAND_AREA_RATIO = 0.55
_OUTER_DARK_DILATE_MIN_PX = 3
_ERODE_KERNEL = np.ones((3, 3), dtype=np.uint8)
_CROSS_KERNEL_4 = np.array(
    [[0, 1, 0], [1, 1, 1], [0, 1, 0]],
    dtype=np.uint8,
)


def effective_cutout_width_px(
    image_shape: tuple[int, int],
    cutout_width_px: float,
) -> float:
    """Scale cutout width proportionally so holes stay visible on high-res inputs."""
    height, width = image_shape
    scale = max(1.0, max(height, width) / _REF_IMAGE_DIM)
    return float(cutout_width_px) * scale


def bounded_hole_simplify_tolerance(
    image_shape: tuple[int, int],
    config: SvgGenConfig,
) -> float:
    """Cap interior-ring simplification so high simplify_tolerance keeps cutouts."""
    eff_cutout = effective_cutout_width_px(image_shape, config.cutout_width_px)
    return min(config.simplify_tolerance, max(0.5, eff_cutout * 0.4))


def _color_edge_margin_px(
    image_shape: tuple[int, int],
    effective_cutout_px: float,
) -> int:
    """Compute perimeter exclusion margin in pixels for color_edges detection."""
    height, width = image_shape
    return max(
        _COLOR_EDGE_MARGIN_MIN_PX,
        int(round(max(width, height) * _COLOR_EDGE_MARGIN_SIZE_RATIO)),
        int(round(effective_cutout_px * _COLOR_EDGE_MARGIN_CUTOUT_MULT)),
    )


def _subject_base_mask(rgba: np.ndarray, outer_mask: np.ndarray) -> np.ndarray:
    """Return foreground mask excluding semi-transparent anti-aliasing fringe."""
    alpha = rgba[:, :, 3]
    if bool(np.any(alpha < _ALPHA_OPAQUE_CHECK)):
        return outer_mask & (alpha >= _SUBJECT_ALPHA_THRESHOLD)
    return outer_mask


def _erode_by_radius(mask: np.ndarray, radius_px: int) -> np.ndarray:
    """Erode a boolean mask with an elliptical structuring element of radius_px."""
    if radius_px <= 0 or not bool(np.any(mask)):
        return mask
    ksize = radius_px * 2 + 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ksize, ksize))
    return cv2.erode(mask.astype(np.uint8), kernel, iterations=1).astype(bool)


def _dilate_by_radius(mask: np.ndarray, radius_px: int) -> np.ndarray:
    """Dilate a boolean mask with an elliptical structuring element of radius_px."""
    if radius_px <= 0 or not bool(np.any(mask)):
        return mask
    ksize = radius_px * 2 + 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ksize, ksize))
    return cv2.dilate(mask.astype(np.uint8), kernel, iterations=1).astype(bool)


def _connected_to_seeds_4(mask: np.ndarray, seeds: np.ndarray) -> np.ndarray:
    """Return 4-connected components of mask that intersect seeds."""
    seed_hits = mask & seeds
    if not bool(np.any(seed_hits)):
        return np.zeros(mask.shape, dtype=bool)
    num_labels, labels = cv2.connectedComponents(
        mask.astype(np.uint8),
        connectivity=4,
    )
    if num_labels <= 1:
        return np.zeros(mask.shape, dtype=bool)
    hit_labels = np.unique(labels[seed_hits])
    hit_labels = hit_labels[hit_labels != 0]
    if hit_labels.size == 0:
        return np.zeros(mask.shape, dtype=bool)
    keep = np.zeros(num_labels, dtype=bool)
    keep[hit_labels] = True
    return keep[labels]


def _outer_dark_outline_exclusion_mask(
    rgba: np.ndarray,
    base_mask: np.ndarray,
    effective_cutout_px: float,
) -> np.ndarray:
    """Detect and dilate a dark outer outline band connected to the subject border."""
    base_area = int(np.count_nonzero(base_mask))
    if base_area == 0:
        return np.zeros(base_mask.shape, dtype=bool)

    rgb = rgba[:, :, :3].astype(np.float32)
    luma = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
    dark_pixels = base_mask & (luma < _OUTER_DARK_LUMA_THRESHOLD)
    if not bool(np.any(dark_pixels)):
        return np.zeros(base_mask.shape, dtype=bool)

    # Zero-pad before eroding so pixels touching the canvas border are still border seeds.
    padded_base = np.pad(base_mask.astype(np.uint8), 1, mode="constant", constant_values=0)
    eroded_1 = cv2.erode(padded_base, _CROSS_KERNEL_4, iterations=1)[1:-1, 1:-1].astype(bool)
    border_seeds = base_mask & ~eroded_1
    dark_seeds = dark_pixels & border_seeds
    if not bool(np.any(dark_seeds)):
        return np.zeros(base_mask.shape, dtype=bool)

    outer_dark = _connected_to_seeds_4(dark_pixels, border_seeds)
    max_band_area = int(round(base_area * _MAX_OUTER_DARK_BAND_AREA_RATIO))
    outer_dark_area = int(np.count_nonzero(outer_dark))

    if outer_dark_area > max_band_area:
        # Handle dark-filled subjects (e.g. violet body luma < 85) with a darker black outline
        # by refining the connected band around the median RGB of the dark outer border.
        seed_rgb = np.median(rgb[dark_seeds], axis=0)
        rgb_dist = np.linalg.norm(rgb - seed_rgb, axis=2)
        tight_dark = dark_pixels & (rgb_dist <= _OUTER_DARK_SEED_RGB_DIST)
        outer_dark = _connected_to_seeds_4(tight_dark, border_seeds)
        outer_dark_area = int(np.count_nonzero(outer_dark))
        if outer_dark_area == 0 or outer_dark_area > max_band_area:
            return np.zeros(base_mask.shape, dtype=bool)

    dilate_px = max(_OUTER_DARK_DILATE_MIN_PX, int(round(effective_cutout_px)))
    return _dilate_by_radius(outer_dark, dilate_px)


def _color_edge_interior_mask(
    rgba: np.ndarray,
    outer_mask: np.ndarray,
    effective_cutout_px: float,
    margin_px: int,
) -> np.ndarray:
    """Return subject interior mask excluding perimeter margin and outer dark outline band."""
    base = _subject_base_mask(rgba, outer_mask)
    interior = _erode_by_radius(base, margin_px)
    if not bool(np.any(interior)):
        return interior
    dark_outline = _outer_dark_outline_exclusion_mask(rgba, base, effective_cutout_px)
    if bool(np.any(dark_outline)):
        interior = interior & ~dark_outline
    return interior


def _drop_tiny_fragments(
    mask: np.ndarray,
    min_area_ratio: float = _MIN_FRAGMENT_AREA_RATIO,
) -> np.ndarray:
    """Discard disconnected fragments smaller than min_area_ratio of the largest component."""
    if not bool(np.any(mask)):
        return mask
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(
        mask.astype(np.uint8),
        connectivity=8,
    )
    if num_labels <= 2:
        return mask
    areas = stats[1:, cv2.CC_STAT_AREA]
    max_area = float(np.max(areas))
    min_keep_area = max_area * min_area_ratio
    keep = areas >= min_keep_area
    if bool(np.all(keep)):
        return mask
    lut = np.zeros(num_labels, dtype=bool)
    lut[1:] = keep
    return lut[labels]


def _compute_interior_mask(rgba: np.ndarray, outer_mask: np.ndarray) -> np.ndarray:
    """Return an eroded subject mask excluding outer edge/anti-aliasing pixels."""
    base = _subject_base_mask(rgba, outer_mask)
    if not bool(np.any(base)):
        return base

    base_u8 = base.astype(np.uint8)
    height, width = outer_mask.shape
    erode_iters = min(
        _MAX_ERODE_ITERATIONS,
        max(2, int(round(max(height, width) / _REF_IMAGE_DIM))),
    )
    eroded = cv2.erode(base_u8, _ERODE_KERNEL, iterations=erode_iters).astype(bool)
    if bool(np.any(eroded)):
        return eroded
    eroded = cv2.erode(base_u8, _ERODE_KERNEL, iterations=2).astype(bool)
    if bool(np.any(eroded)):
        return eroded
    return cv2.erode(base_u8, _ERODE_KERNEL, iterations=1).astype(bool)


def _filter_small_components(mask: np.ndarray, min_area_px: int) -> np.ndarray:
    """Drop connected components smaller than min_area_px pixels."""
    if min_area_px <= 1 or not bool(np.any(mask)):
        return mask
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(
        mask.astype(np.uint8),
        connectivity=8,
    )
    if num_labels <= 1:
        return np.zeros_like(mask, dtype=bool)
    keep = stats[1:, cv2.CC_STAT_AREA] >= min_area_px
    if not bool(np.any(keep)):
        return np.zeros_like(mask, dtype=bool)
    lut = np.zeros(num_labels, dtype=bool)
    lut[1:] = keep
    return lut[labels]


def _extract_luma_cutout_mask(
    rgba: np.ndarray,
    interior_mask: np.ndarray,
    config: SvgGenConfig,
) -> np.ndarray:
    """Detect bright interior regions using absolute or subject-relative luma."""
    if not bool(np.any(interior_mask)):
        return np.zeros(interior_mask.shape, dtype=bool)
    rgb = rgba[:, :, :3].astype(np.float32)
    luma = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]

    bright = interior_mask & (luma > (config.detail_threshold * 255.0))
    filtered = _filter_small_components(bright, config.min_area_px)
    if bool(np.any(filtered)):
        return filtered

    # Fallback for opaque dark-luma subjects where absolute detail_threshold * 255
    # exceeds the entire foreground luminance range (e.g. luma < 128 JPEG masks).
    vals = luma[interior_mask]
    luma_lo = float(np.percentile(vals, 2))
    luma_hi = float(np.percentile(vals, 98))
    if (luma_hi - luma_lo) < _MIN_RELATIVE_LUMA_SPAN:
        return filtered
    rel_threshold = luma_lo + config.detail_threshold * (luma_hi - luma_lo)
    rel_bright = interior_mask & (luma > rel_threshold)
    return _filter_small_components(rel_bright, config.min_area_px)


def _max_channel_sobel_norm(rgb_f32: np.ndarray) -> np.ndarray:
    """Return normalized per-channel Sobel edge magnitude in [0, 1]."""
    smoothed = cv2.GaussianBlur(rgb_f32, (3, 3), 0.8)
    max_mag = np.zeros(rgb_f32.shape[:2], dtype=np.float32)
    for ch in range(3):
        channel = smoothed[:, :, ch]
        gx = cv2.Sobel(channel, cv2.CV_32F, 1, 0, ksize=3) / _SOBEL_STEP_NORMALIZER
        gy = cv2.Sobel(channel, cv2.CV_32F, 0, 1, ksize=3) / _SOBEL_STEP_NORMALIZER
        mag = np.hypot(gx, gy)
        max_mag = np.maximum(max_mag, mag)
    return np.clip(max_mag / 255.0, 0.0, 1.0)


def _extract_color_edge_mask(
    rgba: np.ndarray,
    interior_mask: np.ndarray,
    config: SvgGenConfig,
) -> np.ndarray:
    """Detect per-channel RGB Sobel edges inside the subject mask."""
    if not bool(np.any(interior_mask)):
        return np.zeros(interior_mask.shape, dtype=bool)

    rgb_f32 = rgba[:, :, :3].astype(np.float32)
    edge_norm = _max_channel_sobel_norm(rgb_f32)

    height, width = interior_mask.shape
    if max(height, width) > _HIGH_RES_MULTISCALE_DIM:
        half_w = max(2, width // 2)
        half_h = max(2, height // 2)
        rgb_half = cv2.resize(rgb_f32, (half_w, half_h), interpolation=cv2.INTER_AREA)
        half_edges = _max_channel_sobel_norm(rgb_half)
        half_up = cv2.resize(half_edges, (width, height), interpolation=cv2.INTER_LINEAR)
        edge_norm = np.maximum(edge_norm, half_up)

    # Higher detail_threshold yields a lower cutoff (more sensitivity / detail).
    cutoff = max(0.02, (1.0 - config.detail_threshold) * _EDGE_CUTOFF_SCALE)
    edges = interior_mask & (edge_norm >= cutoff)
    return _filter_small_components(edges, config.min_area_px)


def _expand_edge_cuts(edge_mask: np.ndarray, cutout_width_px: float) -> np.ndarray:
    """Expand detected edge pixels to match effective cutout_width_px."""
    if not bool(np.any(edge_mask)) or cutout_width_px <= 2.0:
        return edge_mask
    height, width = edge_mask.shape
    max_radius = max(1, max(height, width) // _MAX_EXPAND_RADIUS_DIVISOR)
    extra_radius = min(max_radius, max(1, int(round((cutout_width_px - 2.0) * 0.5))))
    ksize = extra_radius * 2 + 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ksize, ksize))
    return cv2.dilate(edge_mask.astype(np.uint8), kernel, iterations=1).astype(bool)


def apply_interior_cutouts(
    rgba: np.ndarray,
    outer_mask: np.ndarray,
    config: SvgGenConfig,
) -> np.ndarray:
    """Subtract interior detail cutouts from outer_mask for mono_icon mode."""
    if config.interior_mode == SvgInteriorMode.SILHOUETTE:
        return outer_mask

    if config.interior_mode == SvgInteriorMode.LUMA_CUTOUT:
        interior = _compute_interior_mask(rgba, outer_mask)
        if not bool(np.any(interior)):
            return outer_mask
        cuts = _extract_luma_cutout_mask(rgba, interior, config)
        if not bool(np.any(cuts)):
            return outer_mask
        return outer_mask & ~cuts

    if config.interior_mode == SvgInteriorMode.COLOR_EDGES:
        eff_width = effective_cutout_width_px(outer_mask.shape, config.cutout_width_px)
        margin_px = _color_edge_margin_px(outer_mask.shape, eff_width)
        interior = _color_edge_interior_mask(rgba, outer_mask, eff_width, margin_px)
        if not bool(np.any(interior)):
            return outer_mask
        edges = _extract_color_edge_mask(rgba, interior, config)
        cuts = _expand_edge_cuts(edges, eff_width)
        # Clip cuts inside an eroded perimeter so no thin outer shell splits off.
        clip_radius = max(1, int(round(margin_px * _COLOR_EDGE_CLIP_MARGIN_RATIO)))
        safe_zone = _erode_by_radius(outer_mask, clip_radius)
        if not bool(np.any(safe_zone)):
            return outer_mask
        cuts = cuts & safe_zone
        if not bool(np.any(cuts)):
            return outer_mask
        result = outer_mask & ~cuts
        return _drop_tiny_fragments(result, _MIN_FRAGMENT_AREA_RATIO)

    return outer_mask


def _raw_contours_to_points(
    mask: np.ndarray,
    simplify_tolerance: float,
    min_area_px: int,
    *,
    retrieval_mode: int,
    allow_thin_edges: bool,
) -> list[Contour]:
    if not bool(np.any(mask)):
        return []
    padded = np.pad(mask.astype(np.uint8) * 255, 1, mode="constant", constant_values=0)
    raw_contours, _ = cv2.findContours(
        padded,
        retrieval_mode,
        cv2.CHAIN_APPROX_SIMPLE,
    )
    if not raw_contours:
        return []

    contours: list[Contour] = []
    min_perimeter = max(8.0, float(min_area_px))
    for raw in raw_contours:
        area = abs(cv2.contourArea(raw))
        if area < min_area_px:
            if not allow_thin_edges or cv2.arcLength(raw, True) < min_perimeter:
                continue
        approx = raw
        if simplify_tolerance > 0.0:
            approx = cv2.approxPolyDP(raw, epsilon=simplify_tolerance, closed=True)
        pts = approx.reshape(-1, 2)
        if len(pts) < 3:
            continue
        contours.append(tuple((float(p[0]) - 1.0, float(p[1]) - 1.0) for p in pts))
    return contours


def extract_interior_outline_contours(
    rgba: np.ndarray,
    outer_mask: np.ndarray,
    config: SvgGenConfig,
) -> list[Contour]:
    """Extract interior detail contours for outline mode."""
    if config.interior_mode == SvgInteriorMode.SILHOUETTE:
        return []

    interior_tol = bounded_hole_simplify_tolerance(outer_mask.shape, config)
    if config.interior_mode == SvgInteriorMode.LUMA_CUTOUT:
        interior = _compute_interior_mask(rgba, outer_mask)
        if not bool(np.any(interior)):
            return []
        regions = _extract_luma_cutout_mask(rgba, interior, config)
        return _raw_contours_to_points(
            regions,
            simplify_tolerance=interior_tol,
            min_area_px=config.min_area_px,
            retrieval_mode=cv2.RETR_CCOMP,
            allow_thin_edges=False,
        )

    if config.interior_mode == SvgInteriorMode.COLOR_EDGES:
        eff_width = effective_cutout_width_px(outer_mask.shape, config.cutout_width_px)
        margin_px = _color_edge_margin_px(outer_mask.shape, eff_width)
        interior = _color_edge_interior_mask(rgba, outer_mask, eff_width, margin_px)
        if not bool(np.any(interior)):
            return []
        edges = _extract_color_edge_mask(rgba, interior, config)
        return _raw_contours_to_points(
            edges,
            simplify_tolerance=interior_tol,
            min_area_px=config.min_area_px,
            retrieval_mode=cv2.RETR_EXTERNAL,
            allow_thin_edges=True,
        )

    return []


__all__ = [
    "apply_interior_cutouts",
    "bounded_hole_simplify_tolerance",
    "effective_cutout_width_px",
    "extract_interior_outline_contours",
]
