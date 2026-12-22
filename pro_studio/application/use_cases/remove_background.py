"""CPU-only use case to remove image backgrounds at original resolution (soft alpha preserved).

Reuses Pro's ``BackgroundRemovalPort`` without pixelization, animation, or any 3D/GPU stack.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Protocol

import numpy as np
from PIL import Image

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.pixel_art_ports import (
    BackgroundRemovalPort,
    DEFAULT_REMBG_MODEL,
    validate_rembg_model,
)

_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9_-]+")
_MAX_STEM_LEN = 64


def sanitize_output_filename(source_filename: str) -> str:
    """Derive a traversal-safe ``<stem>_nobg.png`` filename from an upload name."""
    raw_name = Path(str(source_filename or "image")).name
    stem = Path(raw_name).stem
    cleaned = _SAFE_STEM_RE.sub("_", stem).strip("._-")
    if not cleaned:
        cleaned = "image"
    return f"{cleaned[:_MAX_STEM_LEN]}_nobg.png"


def autocrop_soft_alpha(image: Image.Image) -> Image.Image:
    """Crop tightly to pixels with ``alpha > 0`` while preserving original soft alpha values."""
    arr = np.asarray(image.convert("RGBA"), dtype=np.uint8).copy()
    visible = arr[..., 3] > 0
    if not np.any(visible):
        raise ProValidationError(
            "Image contains no visible foreground pixels after background removal."
        )
    ys, xs = np.where(visible)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    return Image.fromarray(arr[y0:y1, x0:x1].copy(), mode="RGBA")


class RemoveBackgroundRepositoryPort(Protocol):
    """Port for UUID-isolated persistence of background-removed PNG outputs."""

    def allocate_asset_id(self) -> str: ...

    def save_png(self, asset_id: str, filename: str, image: Image.Image) -> Path: ...

    def public_url(self, asset_id: str, filename: str) -> str: ...


@dataclass(frozen=True)
class RemoveBackgroundCommand:
    """Validated input for one standalone Remove BG request."""

    image: Any
    autocrop: bool = False
    source_filename: str = "upload"
    model: str = DEFAULT_REMBG_MODEL
    alpha_matting: bool = False


@dataclass(frozen=True)
class RemoveBackgroundResult:
    """Output contract returned by POST /api/pro/remove-bg."""

    asset_id: str
    filename: str
    png_url: str
    width: int
    height: int
    autocropped: bool
    backend_used: str = "custom"
    model: str = DEFAULT_REMBG_MODEL
    alpha_matting: bool = False
    warning: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "filename": self.filename,
            "png_url": self.png_url,
            "width": self.width,
            "height": self.height,
            "autocropped": self.autocropped,
            "backend_used": self.backend_used,
            "model": self.model,
            "alpha_matting": self.alpha_matting,
            "warning": self.warning,
        }


class RemoveBackgroundUseCase:
    """Runs background removal at full resolution with optional transparent-margin autocrop."""

    def __init__(
        self,
        *,
        background_remover: BackgroundRemovalPort,
        repository: RemoveBackgroundRepositoryPort,
    ) -> None:
        self._background_remover = background_remover
        self._repository = repository

    def execute(self, cmd: RemoveBackgroundCommand) -> RemoveBackgroundResult:
        if not isinstance(cmd, RemoveBackgroundCommand):
            raise ProValidationError("RemoveBackgroundUseCase expects a RemoveBackgroundCommand.")
        if cmd.image is None or not isinstance(cmd.image, Image.Image):
            raise ProValidationError("RemoveBackgroundCommand.image must be a PIL Image.")
        if not isinstance(cmd.autocrop, bool):
            raise ProValidationError("RemoveBackgroundCommand.autocrop must be a boolean.")
        if not isinstance(cmd.alpha_matting, bool):
            raise ProValidationError("RemoveBackgroundCommand.alpha_matting must be a boolean.")
        model_name = validate_rembg_model(cmd.model)

        rgba_input = cmd.image.convert("RGBA")
        meta_fn = getattr(self._background_remover, "remove_background_with_meta", None)
        if callable(meta_fn):
            outcome = meta_fn(
                rgba_input,
                model=model_name,
                alpha_matting=cmd.alpha_matting,
            )
            removed = outcome.image
            backend_used = str(outcome.backend_used)
            effective_model = str(outcome.model)
            used_alpha_matting = bool(outcome.alpha_matting)
            warning = outcome.warning
        else:
            removed = self._background_remover.remove_background(rgba_input)
            backend_used = "custom"
            effective_model = model_name
            used_alpha_matting = bool(cmd.alpha_matting)
            warning = None

        if not isinstance(removed, Image.Image):
            raise ProValidationError("Background remover must return a PIL Image.")
        output = removed.convert("RGBA")

        if cmd.autocrop:
            output = autocrop_soft_alpha(output)

        width, height = output.size
        filename = sanitize_output_filename(cmd.source_filename)
        asset_id = self._repository.allocate_asset_id()
        saved_path = self._repository.save_png(asset_id, filename, output)
        if not Path(saved_path).is_file():
            raise ProValidationError("Remove BG repository did not persist the output PNG.")

        return RemoveBackgroundResult(
            asset_id=asset_id,
            filename=filename,
            png_url=self._repository.public_url(asset_id, filename),
            width=int(width),
            height=int(height),
            autocropped=bool(cmd.autocrop),
            backend_used=backend_used,
            model=effective_model,
            alpha_matting=used_alpha_matting,
            warning=warning,
        )


__all__ = [
    "RemoveBackgroundCommand",
    "RemoveBackgroundRepositoryPort",
    "RemoveBackgroundResult",
    "RemoveBackgroundUseCase",
    "autocrop_soft_alpha",
    "sanitize_output_filename",
]
