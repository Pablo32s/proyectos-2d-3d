"""Pydantic HTTP schemas for B2 Phase 1 modular humanoid routes."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class HumanoidRigOptionSchema(BaseModel):
    value: str
    label: str


class HumanoidMorphRangeSchema(BaseModel):
    min: float
    max: float
    default: float


class HumanoidOptionsResponse(BaseModel):
    blender_available: bool
    mpfb2_available: bool
    reason: Optional[str] = None
    rigs: list[HumanoidRigOptionSchema]
    engines: list[str]
    morphology: dict[str, HumanoidMorphRangeSchema]
    defaults: dict[str, object]


class HumanoidGenerateRequest(BaseModel):
    gender: float = 0.5
    age: float = 0.5
    muscle: float = 0.5
    weight: float = 0.5
    proportions: float = 0.5
    height_m: float = 1.75
    rig_type: str = "game_engine"
    target_engine: str = "universal_glb"
    export_fbx: bool = False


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


__all__ = [
    "HumanoidGenerateRequest",
    "HumanoidGenerateResponse",
    "HumanoidMorphRangeSchema",
    "HumanoidOptionsResponse",
    "HumanoidRigOptionSchema",
]
