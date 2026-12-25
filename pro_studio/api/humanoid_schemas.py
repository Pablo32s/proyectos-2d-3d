"""Pydantic HTTP schemas for B2 modular humanoid routes (Phase 1 + Phase 2)."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from pro_studio.domain.humanoid_vos import (
    DEFAULT_ACCENT_HEX,
    DEFAULT_HAIR_PRESET,
    DEFAULT_OUTFIT_PRESET,
    DEFAULT_PRIMARY_HEX,
    DEFAULT_SECONDARY_HEX,
)


class HumanoidRigOptionSchema(BaseModel):
    value: str
    label: str


class HumanoidMorphRangeSchema(BaseModel):
    min: float
    max: float
    default: float


class HumanoidWardrobeOptionSchema(BaseModel):
    id: str
    kind: str
    label: str
    description: str = ""
    pieces: list[str] = Field(default_factory=list)
    has_loose_cloth: bool = False


class HumanoidAccessoryOptionSchema(BaseModel):
    id: str
    label: str
    default_socket: str


class HumanoidOptionsResponse(BaseModel):
    blender_available: bool
    mpfb2_available: bool
    reason: Optional[str] = None
    rigs: list[HumanoidRigOptionSchema]
    engines: list[str]
    morphology: dict[str, HumanoidMorphRangeSchema]
    defaults: dict[str, object]
    outfits: list[HumanoidWardrobeOptionSchema] = Field(default_factory=list)
    hairs: list[HumanoidWardrobeOptionSchema] = Field(default_factory=list)
    accessories: list[HumanoidAccessoryOptionSchema] = Field(default_factory=list)
    sockets: list[str] = Field(default_factory=lambda: ["head", "spine_03", "hand_r"])


class HumanoidGenerateRequest(BaseModel):
    gender: float = 0.5
    age: float = 0.5
    muscle: float = 0.5
    weight: float = 0.5
    proportions: float = 0.5
    height_m: float = 1.75
    rig_type: Optional[str] = None
    rig_preset: Optional[str] = None
    target_engine: str = "universal_glb"
    export_fbx: bool = False
    outfit_preset: str = DEFAULT_OUTFIT_PRESET
    hair_preset: str = DEFAULT_HAIR_PRESET
    primary_hex: str = DEFAULT_PRIMARY_HEX
    secondary_hex: str = DEFAULT_SECONDARY_HEX
    accent_hex: str = DEFAULT_ACCENT_HEX
    bake_team_colors: bool = False
    socket_accessories: dict[str, str] = Field(default_factory=dict)


class HumanoidGenerateResponse(BaseModel):
    asset_id: str
    rig_type: str
    target_engine: str
    verts: int
    tris: int
    bones: int
    height_m: float
    files: list[str]
    glb_url: str
    fbx_url: Optional[str] = None
    seconds: float
    warnings: list[str] = Field(default_factory=list)
    outfit_preset: str = DEFAULT_OUTFIT_PRESET
    hair_preset: str = DEFAULT_HAIR_PRESET
    wardrobe_pieces: list[str] = Field(default_factory=list)
    cloth_pin_meshes: list[str] = Field(default_factory=list)
    attached_sockets: list[str] = Field(default_factory=list)
    bake_team_colors: bool = False
    bone_names: list[str] = Field(default_factory=list)


__all__ = [
    "HumanoidAccessoryOptionSchema",
    "HumanoidGenerateRequest",
    "HumanoidGenerateResponse",
    "HumanoidMorphRangeSchema",
    "HumanoidOptionsResponse",
    "HumanoidRigOptionSchema",
    "HumanoidWardrobeOptionSchema",
]
