"""UUID-safe filesystem repository for standalone Remove BG PNG outputs."""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

from PIL import Image

from pro_studio.domain.errors import ProDomainError, ProValidationError

_SAFE_PNG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.png$")


class FilesystemRemoveBgRepository:
    """Stores Remove BG outputs under ``outputs/pro/remove-bg/<uuid>/<filename>``."""

    def __init__(self, output_dir: Path) -> None:
        self._output_dir = Path(output_dir).resolve()
        self._remove_bg_dir = (self._output_dir / "remove-bg").resolve()
        self._remove_bg_dir.mkdir(parents=True, exist_ok=True)

    @property
    def output_dir(self) -> Path:
        return self._remove_bg_dir

    @staticmethod
    def _validate_uuid(asset_id: str) -> str:
        if (
            not isinstance(asset_id, str)
            or not asset_id
            or "/" in asset_id
            or "\\" in asset_id
            or ".." in asset_id
        ):
            raise ProValidationError("Invalid remove-bg asset ID.")
        try:
            parsed = uuid.UUID(asset_id)
        except ValueError as exc:
            raise ProValidationError("Remove-bg asset ID must be a valid UUID.") from exc
        return str(parsed)

    @staticmethod
    def _validate_filename(filename: str) -> str:
        if (
            not isinstance(filename, str)
            or "/" in filename
            or "\\" in filename
            or ".." in filename
            or not _SAFE_PNG_RE.fullmatch(filename)
        ):
            raise ProValidationError("Invalid remove-bg output filename.")
        return filename

    def allocate_asset_id(self) -> str:
        return str(uuid.uuid4())

    def prepare_asset_dir(self, asset_id: str) -> Path:
        uid = self._validate_uuid(asset_id)
        target = (self._remove_bg_dir / uid).resolve()
        if target.parent != self._remove_bg_dir:
            raise ProValidationError("Invalid remove-bg asset directory.")
        target.mkdir(parents=True, exist_ok=True)
        return target

    def save_png(self, asset_id: str, filename: str, image: Any) -> Path:
        uid = self._validate_uuid(asset_id)
        safe_name = self._validate_filename(filename)
        if not isinstance(image, Image.Image):
            raise ProValidationError("Remove-bg output requires a PIL Image.")
        asset_dir = self.prepare_asset_dir(uid)
        target = (asset_dir / safe_name).resolve()
        if target.parent != asset_dir:
            raise ProValidationError("Invalid remove-bg output path.")
        try:
            image.convert("RGBA").save(target, format="PNG")
        except Exception as exc:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
            raise ProDomainError(f"Failed to persist remove-bg PNG: {type(exc).__name__}") from exc
        return target

    def public_url(self, asset_id: str, filename: str) -> str:
        uid = self._validate_uuid(asset_id)
        safe_name = self._validate_filename(filename)
        return f"/pro-outputs/remove-bg/{uid}/{safe_name}"


__all__ = ["FilesystemRemoveBgRepository"]
