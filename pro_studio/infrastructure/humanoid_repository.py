"""UUID-safe filesystem repository for B2 Phase 1 humanoids (outputs/pro/humanoids/<uuid>/)."""

from __future__ import annotations

import uuid
from pathlib import Path

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.humanoid import ALLOWED_HUMANOID_FILENAMES


class FilesystemHumanoidRepository:
    """Stores exported humanoid files under ``<output_dir>/humanoids/<uuid>/``."""

    def __init__(self, output_dir: Path) -> None:
        base = Path(output_dir).resolve()
        self._root = (base / "humanoids").resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    @property
    def root_dir(self) -> Path:
        return self._root

    @staticmethod
    def _validate_uuid(asset_id: str) -> str:
        if (
            not isinstance(asset_id, str)
            or not asset_id
            or "/" in asset_id
            or "\\" in asset_id
            or ".." in asset_id
        ):
            raise ProValidationError("Invalid humanoid asset ID.")
        try:
            parsed = uuid.UUID(asset_id)
        except ValueError as exc:
            raise ProValidationError("Humanoid asset ID must be a valid UUID.") from exc
        return str(parsed)

    @staticmethod
    def _validate_filename(filename: str) -> str:
        if (
            not isinstance(filename, str)
            or not filename
            or "/" in filename
            or "\\" in filename
            or ".." in filename
            or filename not in ALLOWED_HUMANOID_FILENAMES
        ):
            raise ProValidationError("Invalid humanoid filename.")
        return filename

    def allocate_asset_id(self) -> str:
        return str(uuid.uuid4())

    def prepare_asset_dir(self, asset_id: str) -> Path:
        uid = self._validate_uuid(asset_id)
        target = (self._root / uid).resolve()
        if target.parent != self._root:
            raise ProValidationError("Invalid humanoid asset directory.")
        target.mkdir(parents=True, exist_ok=True)
        return target

    def public_url(self, asset_id: str, filename: str) -> str:
        uid = self._validate_uuid(asset_id)
        safe_name = self._validate_filename(filename)
        return f"/pro-outputs/humanoids/{uid}/{safe_name}"


__all__ = ["FilesystemHumanoidRepository"]
