"""Typed Pydantic contracts for the Pro HTTP boundary (Zero Trust DTO isolation)."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel


class PromptRequest(BaseModel):
    entity_type: str
    description: str
    style: Optional[str] = None
    enhance: bool = False


class PromptResponse(BaseModel):
    entity_type: str
    prompt: str
    pose: str
    style: str
    source: str


class TurnaroundRequest(BaseModel):
    entity_type: str
    description: str
    style: Optional[str] = None


class TurnaroundResponse(BaseModel):
    entity_type: str
    prompt: str
    image_data_url: str


class PresetSchema(BaseModel):
    entity_type: str
    pose: str
    min_quads: int
    max_quads: int
    default_quads: int
    max_triangles: int
    default_height_m: float


class PresetsResponse(BaseModel):
    entity_types: list[PresetSchema]
    target_engines: list[str]
    default_target_engine: str
    fbx_target_engines: list[str]
    roughness_styles: dict[str, float]
    texture_sources: list[str]
    allowed_resolutions: list[int]
    default_resolution: int


class GameCreatureResponse(BaseModel):
    id: str
    entity_type: str
    target_engine: str
    format: str
    filename: str
    download_url: str
    low_poly_url: str
    albedo_url: str
    normal_url: str
    ao_url: str
    fbx_url: Optional[str] = None
    texture_source: str
    roughness: float
    height_m: float
    high_poly_faces: int
    low_poly_faces: int
    quad_count: int
    tri_count: int
    triangle_equivalent: int
    max_triangles: int
    within_triangle_budget: bool
    quad_ratio: float
    is_watertight: bool
    is_manifold: bool
    seconds: float
    topology: dict[str, Any]


class ProProgressResponse(BaseModel):
    active: bool
    stage: str
    percent: float
    stage_percent: float
    detail: str
    elapsed_seconds: float


class ProHealthResponse(BaseModel):
    status: str
    pro_ready: bool
    free_submodule_ready: bool
    blender_ready: bool
    cpp_retopo_ready: bool
    pixel_art_ready: bool
    gemini_configured: bool
    free_output_dir: str
    pro_output_dir: str
    log_file: str
