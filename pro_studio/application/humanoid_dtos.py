"""Application DTOs for the B2 Phase 1 modular humanoid pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from pro_studio.domain.humanoid import HumanoidSpec


@dataclass(frozen=True)
class GenerateHumanoidCommand:
    """Command carrying the validated humanoid specification."""

    spec: HumanoidSpec


@dataclass(frozen=True)
class HumanoidOptionsDTO:
    """Available MPFB2 rigs, engines, morphology bounds, defaults, and runtime availability."""

    blender_available: bool
    mpfb2_available: bool
    reason: Optional[str]
    rigs: tuple[dict[str, str], ...]
    engines: tuple[str, ...]
    morphology: dict[str, dict[str, float]]
    defaults: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "blender_available": self.blender_available,
            "mpfb2_available": self.mpfb2_available,
            "reason": self.reason,
            "rigs": [dict(item) for item in self.rigs],
            "engines": list(self.engines),
            "morphology": {k: dict(v) for k, v in self.morphology.items()},
            "defaults": dict(self.defaults),
        }


@dataclass(frozen=True)
class HumanoidResponseDTO:
    """Result DTO returned after generating and exporting a humanoid asset."""

    asset_id: str
    rig_type: str
    target_engine: str
    verts: int
    tris: int
    bones: int
    height_m: float
    files: tuple[str, ...]
    glb_url: str
    fbx_url: Optional[str]
    seconds: float
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "rig_type": self.rig_type,
            "target_engine": self.target_engine,
            "verts": self.verts,
            "tris": self.tris,
            "bones": self.bones,
            "height_m": self.height_m,
            "files": list(self.files),
            "glb_url": self.glb_url,
            "fbx_url": self.fbx_url,
            "seconds": self.seconds,
            "warnings": list(self.warnings),
        }


__all__ = [
    "GenerateHumanoidCommand",
    "HumanoidOptionsDTO",
    "HumanoidResponseDTO",
]
