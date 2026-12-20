"""Bloque C procedural animator: grid-preserving `idle`/`walk`/`run` frames with NumPy.

Frames are produced by cutting proportional regions of the clean base sprite and
shifting whole opaque pixel blocks on the intact pixel grid (no resampling, no blur).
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

WALK_PHASES: tuple[dict[str, object], ...] = (
    {"torso_dy": 1, "left": (-1, -1), "right": (1, 0)},
    {"torso_dy": 0, "left": (0, 0), "right": (0, 0)},
    {"torso_dy": 1, "left": (-1, 0), "right": (1, -1)},
    {"torso_dy": 0, "left": (0, 0), "right": (0, 0)},
)
RUN_PHASES: tuple[dict[str, object], ...] = (
    {"bounce": 0, "shear": 1, "left": (-2, -1), "right": (2, 0)},
    {"bounce": -1, "shear": 0, "left": (-2, 0), "right": (2, 0)},
    {"bounce": -2, "shear": -1, "left": (-2, 0), "right": (2, -1)},
    {"bounce": -1, "shear": 0, "left": (-2, -1), "right": (2, 0)},
)
IDLE_TORSO_OFFSETS: tuple[int, ...] = (0, 1, 1, 0)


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


def _split_x(left: int, right: int) -> int:
    width = right - left + 1
    return left + max(1, width // 2)


def _leg_regions(top: int, bottom: int, left: int, right: int) -> tuple[int, int, int, int]:
    torso_end, legs_start = _vertical_regions(top, bottom)
    split = _split_x(left, right)
    return torso_end, legs_start, left, split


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
    n = arr.shape[0]
    top, bottom, left, right = _sprite_bounds(arr)
    torso_end, legs_start, left, split = _leg_regions(top, bottom, left, right)
    frames: list[np.ndarray] = []
    for phase in WALK_PHASES:
        torso_dy = int(phase["torso_dy"])
        if torso_dy:
            frame = _stable_region_shift(arr, top, torso_end, 0, n, 0, torso_dy)
        else:
            frame = arr.copy()
        ldx, ldy = phase["left"]
        rdx, rdy = phase["right"]
        if ldx or ldy:
            frame = _stable_region_shift(frame, legs_start, bottom + 1, left, split, int(ldx), int(ldy))
        if rdx or rdy:
            frame = _stable_region_shift(frame, legs_start, bottom + 1, split, right + 1, int(rdx), int(rdy))
        frames.append(frame)
    return frames


def build_run_frames(arr: np.ndarray) -> list[np.ndarray]:
    n = arr.shape[0]
    top, bottom, left, right = _sprite_bounds(arr)
    torso_end, legs_start, left, split = _leg_regions(top, bottom, left, right)
    frames: list[np.ndarray] = []
    for phase in RUN_PHASES:
        shear = int(phase["shear"])
        if shear:
            frame = _stable_region_shift(arr, top, torso_end, 0, n, shear, 0)
        else:
            frame = arr.copy()
        ldx, ldy = phase["left"]
        rdx, rdy = phase["right"]
        if ldx or ldy:
            frame = _stable_region_shift(frame, legs_start, bottom + 1, left, split, int(ldx), int(ldy))
        if rdx or rdy:
            frame = _stable_region_shift(frame, legs_start, bottom + 1, split, right + 1, int(rdx), int(rdy))
        bounce = int(phase["bounce"])
        if bounce:
            frame = _translate_sprite(frame, 0, bounce)
        frames.append(frame)
    return frames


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
