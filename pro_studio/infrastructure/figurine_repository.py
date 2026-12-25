"""UUID-safe filesystem repository for B3 print-ready figurines (outputs/pro/figurines/<uuid>/).

Zero imports of bpy, torch, hy3dgen, or trimesh.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from pro_studio.domain.errors import ProDomainError, ProValidationError
from pro_studio.domain.figurine import (
    ALLOWED_FIGURINE_FILENAMES,
    ALLOWED_FIGURINE_INPUT_EXTENSIONS,
)


class FilesystemFigurineRepository:
    """Stores print figurine inputs and exported STL/GLB files under ``<output_dir>/figurines/<uuid>/``."""

    def __init__(self, output_dir: Path) -> None:
        base = Path(output_dir).resolve()
        self._root = (base / "figurines").resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    @property
    def root_dir(self) -> Path:
        return self._root

    @staticmethod
    def _validate_uuid(job_id: str) -> str:
        if (
            not isinstance(job_id, str)
            or not job_id
            or "/" in job_id
            or "\\" in job_id
            or ".." in job_id
            or "\x00" in job_id
        ):
            raise ProValidationError("Invalid figurine job ID.")
        try:
            parsed = uuid.UUID(job_id)
        except ValueError as exc:
            raise ProValidationError("Figurine job ID must be a valid UUID.") from exc
        return str(parsed)

    @staticmethod
    def _validate_input_extension(filename: str) -> str:
        if (
            not isinstance(filename, str)
            or not filename.strip()
            or "/" in filename
            or "\\" in filename
            or ".." in filename
            or "\x00" in filename
        ):
            raise ProValidationError("Invalid uploaded figurine mesh filename.")
        ext = Path(filename.strip()).suffix.lower()
        if ext not in ALLOWED_FIGURINE_INPUT_EXTENSIONS:
            raise ProValidationError("Uploaded figurine mesh must be a .glb or .obj file.")
        return ext

    @staticmethod
    def _validate_output_filename(filename: str) -> str:
        if (
            not isinstance(filename, str)
            or not filename
            or "/" in filename
            or "\\" in filename
            or ".." in filename
            or "\x00" in filename
            or filename not in ALLOWED_FIGURINE_FILENAMES
        ):
            raise ProValidationError("Invalid figurine artifact filename.")
        return filename

    def allocate_job_id(self) -> str:
        return str(uuid.uuid4())

    def prepare_job_dir(self, job_id: str) -> Path:
        uid = self._validate_uuid(job_id)
        target = (self._root / uid).resolve()
        if target.parent != self._root:
            raise ProValidationError("Invalid figurine job directory.")
        target.mkdir(parents=True, exist_ok=True)
        return target

    def save_input_mesh(self, job_id: str, filename: str, raw_bytes: bytes) -> Path:
        uid = self._validate_uuid(job_id)
        ext = self._validate_input_extension(filename)
        if not isinstance(raw_bytes, (bytes, bytearray)) or len(raw_bytes) == 0:
            raise ProValidationError("Uploaded figurine mesh file is empty.")
        job_dir = self.prepare_job_dir(uid)
        target = (job_dir / f"input{ext}").resolve()
        if target.parent != job_dir:
            raise ProValidationError("Invalid figurine input path.")
        try:
            target.write_bytes(bytes(raw_bytes))
        except OSError as exc:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
            raise ProDomainError(
                f"Failed to persist uploaded figurine mesh: {type(exc).__name__}"
            ) from exc
        return target

    def resolve_artifact_path(self, job_id: str, filename: str) -> Path:
        uid = self._validate_uuid(job_id)
        safe_name = self._validate_output_filename(filename)
        job_dir = (self._root / uid).resolve()
        if job_dir.parent != self._root:
            raise ProValidationError("Invalid figurine job directory.")
        target = (job_dir / safe_name).resolve()
        if target.parent != job_dir:
            raise ProValidationError("Invalid figurine artifact path.")
        return target

    def public_url(self, job_id: str, filename: str) -> str:
        uid = self._validate_uuid(job_id)
        safe_name = self._validate_output_filename(filename)
        return f"/pro-outputs/figurines/{uid}/{safe_name}"


__all__ = ["FilesystemFigurineRepository"]
