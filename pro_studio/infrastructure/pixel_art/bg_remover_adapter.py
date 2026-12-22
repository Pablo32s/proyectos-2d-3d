"""Decoupled background-removal adapter powered by ``rembg`` (CPU ONNX, lazy import).

Primary path runs ``rembg`` with thread-safe in-memory session caching keyed by model
name so ``.onnx`` weights are loaded once per model and reused across requests. Zero
``torch``, ``bpy``, ``hy3dgen``, ``trimesh`` or ``blender`` imports exist here. When
``rembg`` cannot load or fails at runtime (offline/network error), the adapter falls
back to the pure Pillow/NumPy border-color heuristic and reports both
``backend_used="fallback:border_color"`` and a descriptive ``warning`` so fallbacks
are never silent.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any, Callable, Optional

import numpy as np
from PIL import Image

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.pixel_art_ports import (
    DEFAULT_REMBG_MODEL,
    SUPPORTED_REMBG_MODELS,
    validate_rembg_model,
)
from pro_studio.infrastructure.free_bridge import ensure_free_submodule_on_path

logger = logging.getLogger("pro_studio.pixel_art.bg_remover")

_ALPHA_MATTING_FG_THRESHOLD = 240
_ALPHA_MATTING_BG_THRESHOLD = 10
_ALPHA_MATTING_ERODE_SIZE = 10


@dataclass(frozen=True)
class BackgroundRemovalOutcome:
    """Result + execution provenance returned by ``remove_background_with_meta``."""

    image: Image.Image
    backend_used: str
    model: str
    alpha_matting: bool = False
    warning: Optional[str] = None


def _load_rembg() -> Any:
    """Lazily import ``rembg`` (module-level for test patching; zero top-level ONNX load)."""
    import rembg  # noqa: WPS433 (lazy import)

    return rembg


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


def _normalize_cutout(result: Any) -> Image.Image:
    if not isinstance(result, Image.Image):
        raise ProValidationError("Background segmenter must return a PIL Image.")
    arr = np.asarray(result.convert("RGBA"), dtype=np.uint8).copy()
    _zero_transparent_rgb(arr)
    return Image.fromarray(arr, mode="RGBA")


def _fallback_remove_background(rgba: Image.Image) -> Image.Image:
    """Pure Pillow/NumPy silhouette extraction used when rembg is unavailable."""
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
    """Implements Pro's ``BackgroundRemovalPort`` using cached ``rembg`` ONNX sessions."""

    def __init__(
        self,
        *,
        segmenter: Any = None,
        rembg_fn: Optional[Callable[[Image.Image], Image.Image]] = None,
        default_model: str = DEFAULT_REMBG_MODEL,
        session_cache: Optional[dict[str, Any]] = None,
        session_lock: Optional[threading.Lock] = None,
    ) -> None:
        self._segmenter = segmenter
        self._rembg_fn = rembg_fn
        self._default_model = validate_rembg_model(default_model)
        self._sessions: dict[str, Any] = session_cache if session_cache is not None else {}
        self._session_lock = session_lock if session_lock is not None else threading.Lock()

    @property
    def default_model(self) -> str:
        return self._default_model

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

    def _get_rembg_session(self, rembg_mod: Any, model_name: str) -> Any:
        with self._session_lock:
            cached = self._sessions.get(model_name)
            if cached is not None:
                return cached
            session = rembg_mod.new_session(model_name)
            self._sessions[model_name] = session
            return session

    def _run_rembg(
        self,
        image: Image.Image,
        *,
        model_name: str,
        alpha_matting: bool,
    ) -> BackgroundRemovalOutcome:
        rembg_mod = _load_rembg()
        session = self._get_rembg_session(rembg_mod, model_name)

        if not alpha_matting:
            raw = rembg_mod.remove(image, session=session, alpha_matting=False)
            return BackgroundRemovalOutcome(
                image=_normalize_cutout(raw),
                backend_used=f"rembg:{model_name}",
                model=model_name,
                alpha_matting=False,
                warning=None,
            )

        try:
            raw = rembg_mod.remove(
                image,
                session=session,
                alpha_matting=True,
                alpha_matting_foreground_threshold=_ALPHA_MATTING_FG_THRESHOLD,
                alpha_matting_background_threshold=_ALPHA_MATTING_BG_THRESHOLD,
                alpha_matting_erode_size=_ALPHA_MATTING_ERODE_SIZE,
            )
            return BackgroundRemovalOutcome(
                image=_normalize_cutout(raw),
                backend_used=f"rembg:{model_name}",
                model=model_name,
                alpha_matting=True,
                warning=None,
            )
        except Exception as exc:  # noqa: BLE001 - pymatting can fail on tiny/uniform masks
            warning = (
                f"Alpha matting failed ({type(exc).__name__}: {exc}); "
                "completed without alpha matting."
            )
            logger.warning("rembg(%s) %s", model_name, warning)
            raw = rembg_mod.remove(image, session=session, alpha_matting=False)
            return BackgroundRemovalOutcome(
                image=_normalize_cutout(raw),
                backend_used=f"rembg:{model_name}",
                model=model_name,
                alpha_matting=False,
                warning=warning,
            )

    def remove_background_with_meta(
        self,
        image: Any,
        *,
        model: Optional[str] = None,
        alpha_matting: bool = False,
    ) -> BackgroundRemovalOutcome:
        work = self._as_rgba(image)
        if not isinstance(alpha_matting, bool):
            raise ProValidationError("alpha_matting must be a boolean.")
        effective_model = validate_rembg_model(self._default_model if model is None else model)

        if self._segmenter is not None:
            segmented = self._segment_with(self._segmenter, work)
            return BackgroundRemovalOutcome(
                image=self._decontaminate(segmented),
                backend_used="custom_segmenter",
                model=effective_model,
                alpha_matting=alpha_matting,
                warning=None,
            )

        if self._rembg_fn is not None:
            try:
                segmenter_cls, decontaminate_fn = _load_free_vision()
                segmenter = segmenter_cls(
                    rembg_fn=self._rembg_fn,
                    allow_optional_hf_local=False,
                )
                segmented = self._segment_with(segmenter, work)
                return BackgroundRemovalOutcome(
                    image=self._decontaminate(segmented, decontaminate_fn),
                    backend_used="free_vision",
                    model=effective_model,
                    alpha_matting=alpha_matting,
                    warning=None,
                )
            except Exception as exc:  # noqa: BLE001 - explicit fallback reporting
                warning = (
                    f"Injected rembg_fn segmenter failed ({type(exc).__name__}: {exc}). "
                    "Used border-color heuristic fallback."
                )
                logger.warning("%s", warning)
                return BackgroundRemovalOutcome(
                    image=_fallback_remove_background(work),
                    backend_used="fallback:border_color",
                    model=effective_model,
                    alpha_matting=False,
                    warning=warning,
                )

        try:
            return self._run_rembg(
                work,
                model_name=effective_model,
                alpha_matting=alpha_matting,
            )
        except Exception as exc:  # noqa: BLE001 - explicit non-silent fallback when rembg fails
            warning = (
                f"rembg ({effective_model}) unavailable ({type(exc).__name__}: {exc}). "
                "Used border-color heuristic fallback; edges may degrade on low-contrast photos."
            )
            logger.warning("%s", warning)
            return BackgroundRemovalOutcome(
                image=_fallback_remove_background(work),
                backend_used="fallback:border_color",
                model=effective_model,
                alpha_matting=False,
                warning=warning,
            )

    def remove_background(self, image: Any) -> Image.Image:
        """``BackgroundRemovalPort`` method using the adapter's default model."""
        return self.remove_background_with_meta(
            image,
            model=self._default_model,
            alpha_matting=False,
        ).image


__all__ = [
    "BackgroundRemovalOutcome",
    "DEFAULT_REMBG_MODEL",
    "FreeForegroundRemoverAdapter",
    "SUPPORTED_REMBG_MODELS",
    "_fallback_remove_background",
    "_load_rembg",
]
