"""Bloque C procedural animator: grid-preserving `idle`/`walk`/`run` frames with NumPy.

Frames are produced strictly on the intact pixel grid (no resampling, no blur).
For `walk` and `run`, the lower third of the alpha channel is inspected automatically:
- **Compact sprites** (no clear central gap between legs) use continuous row-wise
  deformation (bobbing, alternating lower sway, progressive forward shear, and
  bottom-anchored squash & stretch) so no transparent center crack can ever open.
- **Biped sprites** (clear bottom-reaching central gap separating two legs) animate
  each leg with hip-anchored progressive row shear and non-positive vertical lift so
  the torso never disconnects and no artificial cuts are introduced.
"""

from __future__ import annotations

import numpy as np
from PIL import Image

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.pixel_art import (
    AnimationName,
    DEFAULT_ANIMATION_SPECS,
    PixelArtConfig,
)

IDLE_TORSO_OFFSETS: tuple[int, ...] = (0, 1, 1, 0)

COMPACT_WALK_PHASES: tuple[dict[str, int], ...] = (
    {"bounce": 0, "sway": -1},
    {"bounce": -1, "sway": 0},
    {"bounce": 0, "sway": 1},
    {"bounce": -1, "sway": 0},
)
COMPACT_RUN_PHASES: tuple[dict[str, float], ...] = (
    {"bounce": 0, "lean": 1, "scale_y": 0.90, "scale_x": 1.08},
    {"bounce": -1, "lean": 2, "scale_y": 1.00, "scale_x": 1.00},
    {"bounce": -2, "lean": 2, "scale_y": 1.06, "scale_x": 1.00},
    {"bounce": -1, "lean": 1, "scale_y": 1.00, "scale_x": 1.00},
)
BIPED_WALK_PHASES: tuple[dict[str, object], ...] = (
    {"torso_dy": 1, "left": (-1, -1), "right": (1, 0)},
    {"torso_dy": 0, "left": (0, 0), "right": (0, 0)},
    {"torso_dy": 1, "left": (1, 0), "right": (-1, -1)},
    {"torso_dy": 0, "left": (0, 0), "right": (0, 0)},
)
BIPED_RUN_PHASES: tuple[dict[str, object], ...] = (
    {"bounce": 0, "lean": 1, "left": (-2, -1), "right": (2, 0)},
    {"bounce": -1, "lean": 1, "left": (-1, 0), "right": (1, -1)},
    {"bounce": -2, "lean": 2, "left": (2, 0), "right": (-2, -1)},
    {"bounce": -1, "lean": 1, "left": (1, -1), "right": (-1, 0)},
)


def _sprite_bounds(arr: np.ndarray) -> tuple[int, int, int, int]:
    opaque = arr[..., 3] > 0
    if not np.any(opaque):
        raise ProValidationError("Cannot animate an empty sprite.")
    ys = np.where(opaque.any(axis=1))[0]
    xs = np.where(opaque.any(axis=0))[0]
    return int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())


def _vertical_regions(top: int, bottom: int) -> tuple[int, int]:
    """Return (torso_end_exclusive, legs_start_inclusive) for a 65% torso / 30% legs split."""
    height = bottom - top + 1
    torso_end = min(bottom + 1, top + max(1, int(round(height * 0.65))))
    legs_rows = max(1, int(round(height * 0.30)))
    legs_start = max(top, bottom + 1 - legs_rows)
    if torso_end > legs_start - 1 and legs_start - 1 > top:
        torso_end = legs_start - 1
    return torso_end, legs_start


def _split_x(left: int, right: int) -> int:
    width = right - left + 1
    return left + max(1, width // 2)


def _detect_biped_silhouette(
    arr: np.ndarray,
    top: int,
    bottom: int,
    left: int,
    right: int,
) -> tuple[bool, int, int]:
    """Inspect the lower third alpha channel to detect compact vs biped silhouettes.

    Returns ``(is_biped, split_x, legs_start_y)``. A sprite is classified as biped
    only when a transparent column in the central band separates opaque pixels on
    both sides for at least half of the lower third rows and reaches the bottom edge.
    """
    height = bottom - top + 1
    width = right - left + 1
    lower_rows = max(1, int(round(height / 3.0)))
    lower_start = max(top, bottom + 1 - lower_rows)
    fallback_split = _split_x(left, right)
    if width < 4 or lower_rows < 2:
        return False, fallback_split, lower_start

    local = arr[lower_start : bottom + 1, left : right + 1, 3] > 0
    n_rows = local.shape[0]
    center = width // 2
    half_band = max(1, int(round(width * 0.2)))
    band_start = max(1, center - half_band)
    band_end = min(width - 1, center + half_band + 1)
    if band_end <= band_start:
        return False, fallback_split, lower_start

    split_cols_per_row: list[set[int]] = []
    for r in range(n_rows):
        row = local[r]
        cols: set[int] = set()
        for c in range(band_start, band_end):
            if not row[c] and np.any(row[:c]) and np.any(row[c + 1 :]):
                cols.add(c)
        split_cols_per_row.append(cols)

    min_split_rows = max(2, int(np.ceil(n_rows * 0.5)))
    split_row_count = sum(1 for cols in split_cols_per_row if cols)
    if split_row_count < min_split_rows:
        return False, fallback_split, lower_start

    col_counts = {
        c: sum(1 for cols in split_cols_per_row if c in cols)
        for c in range(band_start, band_end)
    }
    best_count = max(col_counts.values())
    if best_count < min_split_rows:
        return False, fallback_split, lower_start

    best_col = min(
        (c for c, count in col_counts.items() if count == best_count),
        key=lambda c: abs(c - center),
    )

    gap_rows = [i for i, cols in enumerate(split_cols_per_row) if best_col in cols]
    # Require the gap to reach the bottom edge so hollow arches/rings stay compact.
    if gap_rows[-1] < n_rows - 2:
        return False, fallback_split, lower_start

    legs_local_start = gap_rows[-1]
    for i in range(len(gap_rows) - 2, -1, -1):
        if gap_rows[i] == legs_local_start - 1:
            legs_local_start = gap_rows[i]
        else:
            break

    return True, left + best_col, lower_start + legs_local_start


def _stable_region_shift(
    arr: np.ndarray,
    y0: int,
    y1: int,
    x0: int,
    x1: int,
    dx: int,
    dy: int,
) -> np.ndarray:
    """Clear a rectangle and redraw its opaque pixels shifted by (dx, dy), clipped to canvas."""
    if dx == 0 and dy == 0:
        return arr.copy()
    n = arr.shape[0]
    y0 = max(0, min(n, int(y0)))
    y1 = max(0, min(n, int(y1)))
    x0 = max(0, min(n, int(x0)))
    x1 = max(0, min(n, int(x1)))
    out = arr.copy()
    if y1 <= y0 or x1 <= x0:
        return out
    region = arr[y0:y1, x0:x1]
    out[y0:y1, x0:x1] = 0
    ys, xs = np.where(region[..., 3] > 0)
    if ys.size == 0:
        return out
    ny = ys + y0 + int(dy)
    nx = xs + x0 + int(dx)
    valid = (ny >= 0) & (ny < n) & (nx >= 0) & (nx < n)
    out[ny[valid], nx[valid]] = region[ys[valid], xs[valid]]
    return out


def _translate_sprite(arr: np.ndarray, dx: int, dy: int) -> np.ndarray:
    """Translate the whole sprite by (dx, dy) without wrap-around, clipped to canvas."""
    if dx == 0 and dy == 0:
        return arr.copy()
    n = arr.shape[0]
    out = np.zeros_like(arr)
    sy0 = max(0, -int(dy))
    sy1 = min(n, n - int(dy))
    sx0 = max(0, -int(dx))
    sx1 = min(n, n - int(dx))
    if sy1 > sy0 and sx1 > sx0:
        out[sy0 + int(dy) : sy1 + int(dy), sx0 + int(dx) : sx1 + int(dx)] = arr[sy0:sy1, sx0:sx1]
    return out


def _composite_opaque(dst: np.ndarray, src: np.ndarray) -> np.ndarray:
    """Composite opaque pixels from ``src`` over ``dst``."""
    mask = src[..., 3] > 0
    if np.any(mask):
        dst[mask] = src[mask]
    return dst


def _safe_up_bounce(requested: int, top: int) -> int:
    """Clamp upward (negative) bounce so the sprite's top row is never clipped."""
    if requested >= 0:
        return int(requested)
    return -min(abs(int(requested)), max(0, int(top)))


def _smooth_row_offsets(num_rows: int, start_dx: int, end_dx: int) -> list[int]:
    """Compute per-row integer shifts tapering smoothly from start_dx to end_dx.

    When ``num_rows > abs(end_dx - start_dx)``, adjacent rows differ by at most 1 px.
    """
    if num_rows <= 0:
        return []
    if num_rows == 1:
        return [int(end_dx)]
    span = num_rows - 1
    return [
        int(round(start_dx + (end_dx - start_dx) * (i / span)))
        for i in range(num_rows)
    ]


def _draw_row_sheared_region(
    dst: np.ndarray,
    src: np.ndarray,
    y0: int,
    y1: int,
    x0: int,
    x1: int,
    *,
    top_dx: int,
    bottom_dx: int,
    dy: int = 0,
) -> np.ndarray:
    """Draw a sub-rectangle shifted row-by-row with rigid horizontal translations."""
    n = src.shape[0]
    y0 = max(0, min(n, int(y0)))
    y1 = max(0, min(n, int(y1)))
    x0 = max(0, min(n, int(x0)))
    x1 = max(0, min(n, int(x1)))
    if y1 <= y0 or x1 <= x0:
        return dst
    offsets = _smooth_row_offsets(y1 - y0, int(top_dx), int(bottom_dx))
    for i, y in enumerate(range(y0, y1)):
        ny = y + int(dy)
        if not (0 <= ny < n):
            continue
        dx = offsets[i]
        row = src[y, x0:x1]
        xs = np.where(row[..., 3] > 0)[0]
        if xs.size == 0:
            continue
        nx = xs + x0 + dx
        valid = (nx >= 0) & (nx < n)
        dst[ny, nx[valid]] = row[xs[valid]]
    return dst


def _squash_stretch_sprite(
    arr: np.ndarray,
    top: int,
    bottom: int,
    left: int,
    right: int,
    *,
    scale_y: float,
    scale_x: float,
) -> np.ndarray:
    """Nearest-neighbor bottom-center squash & stretch without blur or gaps."""
    if scale_y == 1.0 and scale_x == 1.0:
        return arr.copy()
    n = arr.shape[0]
    height = bottom - top + 1
    width = right - left + 1
    if height < 4 or width < 4:
        return arr.copy()

    target_h = int(round(height * scale_y))
    if scale_y < 1.0 and target_h == height and height >= 6:
        target_h = height - 1
    elif scale_y > 1.0 and target_h == height and height >= 6 and height < n:
        target_h = height + 1
    target_h = max(1, min(n, target_h))

    # Never shrink horizontally below original width so central columns stay intact.
    target_w = int(round(width * max(1.0, scale_x)))
    if scale_x > 1.0 and target_w == width and width >= 6 and width + 2 <= n:
        target_w = width + 2
    target_w = max(width, min(n, target_w))

    if target_h == height and target_w == width:
        return arr.copy()

    crop = arr[top : bottom + 1, left : right + 1]
    sy = np.minimum(height - 1, (np.arange(target_h) * height) // target_h)
    sx = np.minimum(width - 1, (np.arange(target_w) * width) // target_w)
    scaled = crop[sy][:, sx]

    out = np.zeros_like(arr)
    center_x = (left + right + 1) / 2.0
    dst_x0 = int(round(center_x - target_w / 2.0))
    dst_x0 = max(0, min(n - target_w, dst_x0))
    dst_y0 = max(0, bottom + 1 - target_h)
    out[dst_y0 : dst_y0 + target_h, dst_x0 : dst_x0 + target_w] = scaled
    return out


def _build_compact_walk_frames(arr: np.ndarray, top: int, bottom: int, left: int, right: int) -> list[np.ndarray]:
    """Continuous walk cycle for compact silhouettes: soft bobbing + lower-third sway."""
    height = bottom - top + 1
    width = right - left + 1
    lower_rows = max(2, int(round(height / 3.0)))
    sway_start = max(top, bottom + 1 - lower_rows)
    max_sway = 1 if width >= 4 else 0

    frames: list[np.ndarray] = []
    for phase in COMPACT_WALK_PHASES:
        sway = int(phase["sway"]) * max_sway
        if sway == 0:
            frame = arr.copy()
        else:
            frame = np.zeros_like(arr)
            frame[top:sway_start] = arr[top:sway_start]
            _draw_row_sheared_region(
                frame,
                arr,
                sway_start,
                bottom + 1,
                left,
                right + 1,
                top_dx=0,
                bottom_dx=sway,
            )
        bounce = _safe_up_bounce(int(phase["bounce"]), top)
        if bounce:
            frame = _translate_sprite(frame, 0, bounce)
        frames.append(frame)
    return frames


def _build_compact_run_frames(arr: np.ndarray, top: int, bottom: int, left: int, right: int) -> list[np.ndarray]:
    """Continuous run cycle for compact silhouettes: forward row shear + squash & stretch."""
    height = bottom - top + 1
    width = right - left + 1
    max_lean = max(1, min(2, width // 6)) if width >= 4 else 0

    frames: list[np.ndarray] = []
    for phase in COMPACT_RUN_PHASES:
        deformed = _squash_stretch_sprite(
            arr,
            top,
            bottom,
            left,
            right,
            scale_y=float(phase["scale_y"]),
            scale_x=float(phase["scale_x"]),
        )
        d_top, d_bottom, d_left, d_right = _sprite_bounds(deformed)
        d_height = d_bottom - d_top + 1
        lean_target = int(phase["lean"])
        lean = min(lean_target, max_lean, max(0, d_height - 1))
        if lean > 0:
            sheared = np.zeros_like(deformed)
            _draw_row_sheared_region(
                sheared,
                deformed,
                d_top,
                d_bottom + 1,
                d_left,
                d_right + 1,
                top_dx=lean,
                bottom_dx=0,
            )
            frame = sheared
        else:
            frame = deformed
        bounce = _safe_up_bounce(int(phase["bounce"]), d_top)
        if bounce:
            frame = _translate_sprite(frame, 0, bounce)
        frames.append(frame)
    return frames


def _build_biped_walk_frames(
    arr: np.ndarray,
    top: int,
    bottom: int,
    left: int,
    right: int,
    split_x: int,
    legs_start_y: int,
) -> list[np.ndarray]:
    """Biped walk cycle: hip-anchored leg stride behind intact bobbing torso."""
    leg_height = bottom + 1 - legs_start_y
    max_stride = max(1, min(1, leg_height - 1)) if leg_height >= 2 else 0

    frames: list[np.ndarray] = []
    for phase in BIPED_WALK_PHASES:
        ldx, ldy = phase["left"]
        rdx, rdy = phase["right"]
        frame = np.zeros_like(arr)
        _draw_row_sheared_region(
            frame,
            arr,
            legs_start_y,
            bottom + 1,
            left,
            split_x,
            top_dx=0,
            bottom_dx=max(-max_stride, min(max_stride, int(ldx))),
            dy=min(0, int(ldy)),
        )
        _draw_row_sheared_region(
            frame,
            arr,
            legs_start_y,
            bottom + 1,
            split_x,
            right + 1,
            top_dx=0,
            bottom_dx=max(-max_stride, min(max_stride, int(rdx))),
            dy=min(0, int(rdy)),
        )
        torso_layer = np.zeros_like(arr)
        torso_layer[top:legs_start_y] = arr[top:legs_start_y]
        torso_dy = int(phase["torso_dy"])
        if torso_dy:
            torso_layer = _translate_sprite(torso_layer, 0, torso_dy)
        _composite_opaque(frame, torso_layer)
        frames.append(frame)
    return frames


def _build_biped_run_frames(
    arr: np.ndarray,
    top: int,
    bottom: int,
    left: int,
    right: int,
    split_x: int,
    legs_start_y: int,
) -> list[np.ndarray]:
    """Biped run cycle: progressive forward torso lean + hip-anchored leg stride + bounce."""
    leg_height = bottom + 1 - legs_start_y
    torso_height = legs_start_y - top
    max_stride = max(1, min(2, leg_height - 1)) if leg_height >= 2 else 0
    max_lean = max(1, min(2, torso_height // 3)) if torso_height >= 3 else 0

    frames: list[np.ndarray] = []
    for phase in BIPED_RUN_PHASES:
        ldx, ldy = phase["left"]
        rdx, rdy = phase["right"]
        frame = np.zeros_like(arr)
        _draw_row_sheared_region(
            frame,
            arr,
            legs_start_y,
            bottom + 1,
            left,
            split_x,
            top_dx=0,
            bottom_dx=max(-max_stride, min(max_stride, int(ldx))),
            dy=min(0, int(ldy)),
        )
        _draw_row_sheared_region(
            frame,
            arr,
            legs_start_y,
            bottom + 1,
            split_x,
            right + 1,
            top_dx=0,
            bottom_dx=max(-max_stride, min(max_stride, int(rdx))),
            dy=min(0, int(rdy)),
        )
        torso_layer = np.zeros_like(arr)
        lean = min(int(phase["lean"]), max_lean)
        _draw_row_sheared_region(
            torso_layer,
            arr,
            top,
            legs_start_y,
            left,
            right + 1,
            top_dx=lean,
            bottom_dx=0,
        )
        _composite_opaque(frame, torso_layer)
        bounce = _safe_up_bounce(int(phase["bounce"]), top)
        if bounce:
            frame = _translate_sprite(frame, 0, bounce)
        frames.append(frame)
    return frames


def build_idle_frames(arr: np.ndarray) -> list[np.ndarray]:
    n = arr.shape[0]
    top, bottom, _, _ = _sprite_bounds(arr)
    torso_end, _ = _vertical_regions(top, bottom)
    frames: list[np.ndarray] = []
    for dy in IDLE_TORSO_OFFSETS:
        if dy == 0:
            frames.append(arr.copy())
        else:
            frames.append(_stable_region_shift(arr, top, torso_end, 0, n, 0, dy))
    return frames


def build_walk_frames(arr: np.ndarray) -> list[np.ndarray]:
    top, bottom, left, right = _sprite_bounds(arr)
    is_biped, split_x, legs_start_y = _detect_biped_silhouette(arr, top, bottom, left, right)
    if is_biped:
        return _build_biped_walk_frames(arr, top, bottom, left, right, split_x, legs_start_y)
    return _build_compact_walk_frames(arr, top, bottom, left, right)


def build_run_frames(arr: np.ndarray) -> list[np.ndarray]:
    top, bottom, left, right = _sprite_bounds(arr)
    is_biped, split_x, legs_start_y = _detect_biped_silhouette(arr, top, bottom, left, right)
    if is_biped:
        return _build_biped_run_frames(arr, top, bottom, left, right, split_x, legs_start_y)
    return _build_compact_run_frames(arr, top, bottom, left, right)


class ProceduralAnimator:
    """Implements Pro's ``ProceduralAnimatorPort`` (Bloque C: animación procedural)."""

    _BUILDERS = {
        AnimationName.IDLE: build_idle_frames,
        AnimationName.WALK: build_walk_frames,
        AnimationName.RUN: build_run_frames,
    }

    def generate(self, base_sprite: Image.Image, config: PixelArtConfig) -> dict[str, list[Image.Image]]:
        if not isinstance(config, PixelArtConfig):
            raise ProValidationError("ProceduralAnimator requires a PixelArtConfig.")
        if not isinstance(base_sprite, Image.Image):
            raise ProValidationError("ProceduralAnimator expects a PIL Image base sprite.")
        arr = np.asarray(base_sprite.convert("RGBA"), dtype=np.uint8).copy()
        n = config.size
        if arr.shape != (n, n, 4):
            raise ProValidationError(
                f"Base sprite must be {n}x{n} RGBA (got {arr.shape[1]}x{arr.shape[0]})."
            )
        _sprite_bounds(arr)
        if config.static_only or not config.generate_animations:
            return {}
        result: dict[str, list[Image.Image]] = {}
        for name in config.generate_animations:
            frames = self._BUILDERS[name](arr)
            expected = DEFAULT_ANIMATION_SPECS[name].frames
            if len(frames) != expected:
                raise ProValidationError(
                    f"Animation '{name.value}' produced {len(frames)} frames (expected {expected})."
                )
            result[name.value] = [Image.fromarray(frame, mode="RGBA") for frame in frames]
        return result


__all__ = [
    "ProceduralAnimator",
    "build_idle_frames",
    "build_run_frames",
    "build_walk_frames",
]
