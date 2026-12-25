"""Application DTOs for the isolated B3 `game_creature` auto-rigging use case."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from pro_studio.domain.auto_rig import (
    DEFAULT_UNIRIG_SEED,
    DEFAULT_UNIRIG_TIMEOUT_S,
)
from pro_studio.domain.game_presets import TargetEngine


@dataclass(frozen=True)
class AutoRigCommand:
    """Inbound command for rigging one uploaded creature mesh."""

    input_bytes: bytes
    source_filename: str
    target_engine: str = TargetEngine.UNIVERSAL_GLB.value
    seed: int = DEFAULT_UNIRIG_SEED
    keep_intermediates: bool = False
    timeout_seconds: int = DEFAULT_UNIRIG_TIMEOUT_S


@dataclass(frozen=True)
class AutoRigResult:
    """Outbound DTO returned to API callers after successful auto-rigging."""

    job_id: str
    filename: str
    glb_url: str
    joint_count: int
    skin_count: int
    target_engine: str
    backend_used: str
    skeleton_fbx_url: Optional[str] = None
    skin_fbx_url: Optional[str] = None
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "job_id": self.job_id,
            "filename": self.filename,
            "glb_url": self.glb_url,
            "joint_count": self.joint_count,
            "skin_count": self.skin_count,
            "target_engine": self.target_engine,
            "backend_used": self.backend_used,
            "skeleton_fbx_url": self.skeleton_fbx_url,
            "skin_fbx_url": self.skin_fbx_url,
            "warnings": list(self.warnings),
        }


__all__ = ["AutoRigCommand", "AutoRigResult"]
