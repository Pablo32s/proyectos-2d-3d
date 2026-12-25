"""Application DTOs for the B2 modular humanoid pipeline (Phase 1 + Phase 2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from pro_studio.domain.humanoid import HumanoidSpec
from pro_studio.domain.humanoid_vos import DEFAULT_HAIR_PRESET, DEFAULT_OUTFIT_PRESET


@dataclass(frozen=True)
class GenerateHumanoidCommand:
    """Command carrying the validated humanoid specification."""

    spec: HumanoidSpec


@dataclass(frozen=True)
class HumanoidOptionsDTO:
    """Available MPFB2 rigs, engines, morphology bounds, wardrobe/hair/accessories, and defaults."""

    blender_available: bool
    mpfb2_available: bool
    reason: Optional[str]
    rigs: tuple[dict[str, str], ...]
    engines: tuple[str, ...]
    morphology: dict[str, dict[str, float]]
    defaults: dict[str, Any]
    outfits: tuple[dict[str, Any], ...] = ()
    hairs: tuple[dict[str, Any], ...] = ()
    accessories: tuple[dict[str, Any], ...] = ()
    sockets: tuple[str, ...] = ("head", "spine_03", "hand_r")

    def to_dict(self) -> dict[str, Any]:
        return {
            "blender_available": self.blender_available,
            "mpfb2_available": self.mpfb2_available,
            "reason": self.reason,
            "rigs": [dict(item) for item in self.rigs],
            "engines": list(self.engines),
            "morphology": {k: dict(v) for k, v in self.morphology.items()},
            "defaults": dict(self.defaults),
            "outfits": [dict(item) for item in self.outfits],
            "hairs": [dict(item) for item in self.hairs],
            "accessories": [dict(item) for item in self.accessories],
            "sockets": list(self.sockets),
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
    outfit_preset: str = DEFAULT_OUTFIT_PRESET
    hair_preset: str = DEFAULT_HAIR_PRESET
    wardrobe_pieces: tuple[str, ...] = ()
    cloth_pin_meshes: tuple[str, ...] = ()
    attached_sockets: tuple[str, ...] = ()
    bake_team_colors: bool = False
    bone_names: tuple[str, ...] = ()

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
            "outfit_preset": self.outfit_preset,
            "hair_preset": self.hair_preset,
            "wardrobe_pieces": list(self.wardrobe_pieces),
            "cloth_pin_meshes": list(self.cloth_pin_meshes),
            "attached_sockets": list(self.attached_sockets),
            "bake_team_colors": self.bake_team_colors,
            "bone_names": list(self.bone_names),
        }


__all__ = [
    "GenerateHumanoidCommand",
    "HumanoidOptionsDTO",
    "HumanoidResponseDTO",
]
