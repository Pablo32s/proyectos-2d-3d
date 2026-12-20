"""Decoupled Pixel Art background-removal adapter over Free's vision segmenter.

Reuses ``studio.infrastructure.vision.segmenter`` (``LocalForegroundSegmenter`` and
``decontaminate_alpha_edges``) read-only through ``free_bridge``. No torch/GPU is loaded:
the default path uses Free's heuristic CPU segmentation (``allow_optional_hf_local=False``)
and a pure Pillow/NumPy fallback keeps unit tests and offline environments working even
when the Free vision module (or OpenCV) is unavailable.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

import numpy as np
from PIL import Image

from pro_studio.domain.errors import ProValidationError
from pro_studio.infrastructure.free_bridge import ensure_free_submodule_on_path

logger = logging.getLogger("pro_studio.pixel_art.bg_remover")


def _load_free_vision() -> tuple[Any, Callable[[Image.Image], Image.Image]]:
    """Lazily import Free's segmenter API (read-only; module-level for test patching)."""
    ensure_free_submodule_on_path()
    from studio.infrastructure.vision.segmenter import (  # noqa: WPS433 (lazy read-only import)
        LocalForegroundSegmenter,
        decontaminate_alpha_edges,
    )

    return LocalForegroundSegmenter, decontaminate_alpha_edges


def _zero_transparent_rgb(arr: np.ndarray) -> np.ndarray:
    arr[arr[..., 3] == 0] = 0
    return arr


def _fallback_remove_background(rgba: Image.Image) -> Image.Image:
    """Pure Pillow/NumPy silhouette extraction used when Free vision is unavailable."""
    arr = np.asarray(rgba.convert("RGBA"), dtype=np.uint8).copy()
    alpha = arr[..., 3]
    if np.any(alpha < 250) and np.any(alpha > 5):
        # Input already carries meaningful alpha: preserve it for the cleaner threshold.
        arr[alpha <= 5] = 0
        return Image.fromarray(arr, mode="RGBA")

    rgb = arr[..., :3].astype(np.float32)
    h, w, _ = rgb.shape
    patch = max(1, min(16, h // 10 or 1, w // 10 or 1))
    patches = [
        rgb[:patch, :patch].reshape(-1, 3),
        rgb[:patch, -patch:].reshape(-1, 3),
        rgb[-patch:, :patch].reshape(-1, 3),
        rgb[-patch:, -patch:].reshape(-1, 3),
    ]
    corners = np.concatenate(patches, axis=0)
    tl, tr, bl, br = [np.median(p, axis=0) for p in patches]
    wy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
    wx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :, None]
    bg_map = (tl * (1.0 - wx) + tr * wx) * (1.0 - wy) + (bl * (1.0 - wx) + br * wx) * wy
    corner_dists = np.concatenate(
        [
            np.linalg.norm(rgb[:patch, :patch] - bg_map[:patch, :patch], axis=-1).ravel(),
            np.linalg.norm(rgb[:patch, -patch:] - bg_map[:patch, -patch:], axis=-1).ravel(),
            np.linalg.norm(rgb[-patch:, :patch] - bg_map[-patch:, :patch], axis=-1).ravel(),
            np.linalg.norm(rgb[-patch:, -patch:] - bg_map[-patch:, -patch:], axis=-1).ravel(),
        ]
    )
    threshold = max(24.0, min(60.0, float(np.percentile(corner_dists, 98)) + 14.0))
    mask = np.linalg.norm(rgb - bg_map, axis=-1) > threshold
    if not np.any(mask):
        bg = np.median(corners, axis=0)
        mask = np.linalg.norm(rgb - bg, axis=-1) > 30.0
    if not np.any(mask):
        # Uniform synthetic input: keep the full opaque image.
        mask = np.ones((h, w), dtype=bool)

    out = np.zeros_like(arr)
    out[mask, :3] = arr[mask, :3]
    out[mask, 3] = 255
    _zero_transparent_rgb(out)
    return Image.fromarray(out, mode="RGBA")


class FreeForegroundRemoverAdapter:
    """Implements Pro's ``BackgroundRemovalPort`` on top of Free's vision segmenter."""

    def __init__(
        self,
        *,
        segmenter: Any = None,
        rembg_fn: Optional[Callable[[Image.Image], Image.Image]] = None,
    ) -> None:
        self._segmenter = segmenter
        self._rembg_fn = rembg_fn

    @staticmethod
    def _as_rgba(image: Any) -> Image.Image:
        if not isinstance(image, Image.Image):
            raise ProValidationError("Pixel Art background remover expects a PIL Image.")
        return image.convert("RGBA")

    @staticmethod
    def _segment_with(segmenter: Any, image: Image.Image) -> Image.Image:
        if hasattr(segmenter, "segment"):
            result = segmenter.segment(image)
        elif callable(segmenter):
            result = segmenter(image)
        else:
            raise TypeError("segmenter must expose segment(image) or be callable.")
        if not isinstance(result, Image.Image):
            raise ProValidationError("Background segmenter must return a PIL Image.")
        return result.convert("RGBA")

    @staticmethod
    def _decontaminate(
        rgba: Image.Image, decontaminate_fn: Optional[Callable[[Image.Image], Image.Image]] = None
    ) -> Image.Image:
        fn = decontaminate_fn
        if fn is None:
            try:
                _, fn = _load_free_vision()
            except Exception:  # Free vision unavailable: skip Free-specific edge pass
                fn = None
        if fn is not None:
            rgba = fn(rgba).convert("RGBA")
        arr = np.asarray(rgba, dtype=np.uint8).copy()
        _zero_transparent_rgb(arr)
        return Image.fromarray(arr, mode="RGBA")

    def remove_background(self, image: Any) -> Image.Image:
        work = self._as_rgba(image)
        if self._segmenter is not None:
            segmented = self._segment_with(self._segmenter, work)
            return self._decontaminate(segmented)

        try:
            segmenter_cls, decontaminate_fn = _load_free_vision()
            segmenter = segmenter_cls(
                rembg_fn=self._rembg_fn,
                allow_optional_hf_local=False,
            )
            segmented = self._segment_with(segmenter, work)
            return self._decontaminate(segmented, decontaminate_fn)
        except Exception as exc:  # noqa: BLE001 - clean fallback without Free/OpenCV/torch
            logger.warning(
                "Free foreground segmenter unavailable or failed (%s: %s); using Pillow/NumPy fallback.",
                type(exc).__name__,
                exc,
            )
            return _fallback_remove_background(work)


__all__ = ["FreeForegroundRemoverAdapter", "_fallback_remove_background"]
