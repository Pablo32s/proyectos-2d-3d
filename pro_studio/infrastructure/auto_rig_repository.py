"""UUID-safe filesystem repository for B3 creature auto-rigging jobs."""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from pro_studio.domain.errors import ProDomainError, ProValidationError

_SAFE_ARTIFACT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.(glb|gltf|obj|fbx)$")


class FilesystemAutoRigRepository:
    """Stores auto-rig jobs under ``outputs/pro/auto-rig/<uuid>/``."""

    def __init__(self, output_dir: Path) -> None:
        self._output_dir = Path(output_dir).resolve()
        self._auto_rig_dir = (self._output_dir / "auto-rig").resolve()
        self._auto_rig_dir.mkdir(parents=True, exist_ok=True)

    @property
    def output_dir(self) -> Path:
        return self._auto_rig_dir

    @staticmethod
    def _validate_uuid(job_id: str) -> str:
        if (
            not isinstance(job_id, str)
            or not job_id
            or "/" in job_id
            or "\\" in job_id
            or ".." in job_id
        ):
            raise ProValidationError("Invalid auto-rig job ID.")
        try:
            parsed = uuid.UUID(job_id)
        except ValueError as exc:
            raise ProValidationError("Auto-rig job ID must be a valid UUID.") from exc
        return str(parsed)

    @staticmethod
    def _validate_filename(filename: str) -> str:
        if (
            not isinstance(filename, str)
            or "/" in filename
            or "\\" in filename
            or ".." in filename
            or not _SAFE_ARTIFACT_RE.fullmatch(filename)
        ):
            raise ProValidationError("Invalid auto-rig artifact filename.")
        return filename

    def allocate_job_id(self) -> str:
        return str(uuid.uuid4())

    def prepare_job_dir(self, job_id: str) -> Path:
        uid = self._validate_uuid(job_id)
        target = (self._auto_rig_dir / uid).resolve()
        if target.parent != self._auto_rig_dir:
            raise ProValidationError("Invalid auto-rig job directory.")
        target.mkdir(parents=True, exist_ok=True)
        return target

    def save_input_mesh(self, job_id: str, filename: str, raw_bytes: bytes) -> Path:
        uid = self._validate_uuid(job_id)
        safe_name = self._validate_filename(filename)
        if not raw_bytes:
            raise ProValidationError("Uploaded mesh file is empty.")
        job_dir = self.prepare_job_dir(uid)
        target = (job_dir / safe_name).resolve()
        if target.parent != job_dir:
            raise ProValidationError("Invalid auto-rig input path.")
        try:
            target.write_bytes(raw_bytes)
        except OSError as exc:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
            raise ProDomainError(f"Failed to persist input mesh: {type(exc).__name__}") from exc
        return target

    def public_url(self, job_id: str, filename: str) -> str:
        uid = self._validate_uuid(job_id)
        safe_name = self._validate_filename(filename)
        return f"/pro-outputs/auto-rig/{uid}/{safe_name}"


__all__ = ["FilesystemAutoRigRepository"]
