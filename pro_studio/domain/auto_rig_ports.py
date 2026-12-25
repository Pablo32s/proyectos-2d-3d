"""Hexagonal ports for the isolated B3 creature auto-rigging pipeline."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from pro_studio.domain.auto_rig import (
    AutoRigArtifacts,
    AutoRigAvailability,
    AutoRigRequest,
)


@runtime_checkable
class AutoRigPort(Protocol):
    """Abstract auto-rigging engine (e.g. UniRig in an isolated Python 3.11 venv)."""

    def availability(self) -> AutoRigAvailability:
        """Report whether the backend checkout, scripts, and isolated venv are ready."""
        ...

    def rig(self, request: AutoRigRequest) -> AutoRigArtifacts:
        """Generate skeleton, skin weights, and merge onto the source mesh as a rigged `.glb`."""
        ...


@runtime_checkable
class AutoRigRepositoryPort(Protocol):
    """UUID-safe filesystem storage for creature auto-rigging jobs."""

    def allocate_job_id(self) -> str:
        """Return a fresh UUID4 job identifier."""
        ...

    def prepare_job_dir(self, job_id: str) -> Path:
        """Create and return the isolated directory for ``job_id``."""
        ...

    def save_input_mesh(self, job_id: str, filename: str, raw_bytes: bytes) -> Path:
        """Persist an uploaded source mesh safely inside the job directory."""
        ...

    def public_url(self, job_id: str, filename: str) -> str:
        """Build the safe ``/pro-outputs/auto-rig/<uuid>/<filename>`` download URL."""
        ...


__all__ = ["AutoRigPort", "AutoRigRepositoryPort"]
