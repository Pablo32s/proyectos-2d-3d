"""Pydantic request and response schemas for the B3 Print-Ready Figurine API.

Zero imports of bpy, torch, hy3dgen, or trimesh.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field

from pro_studio.domain.figurine import (
    FigurinePoseMode,
    FigurineStyle,
    FigurineSubjectScope,
    FigurineViewMode,
)


class FigurineChoiceSchema(BaseModel):
    value: str
    label: str


class FigurineRangeSchema(BaseModel):
    min: float
    max: float


class FigurineProfileDefaultsSchema(BaseModel):
    target_height_mm: float
    relief_strength: float
    base_thickness_mm: float
    voxel_size_min_mm: float
    voxel_size_max_mm: float
    smooth_factor: float
    smooth_iterations: int
    max_tris: int
    bottom_chamfer_mm: float


class FigurinePrinterProfileOptionSchema(BaseModel):
    value: str
    label: str
    defaults: FigurineProfileDefaultsSchema


class FigurineConstraintsSchema(BaseModel):
    target_height_mm: FigurineRangeSchema
    relief_strength: FigurineRangeSchema
    base_diameter_mm: FigurineRangeSchema
    base_thickness_mm: FigurineRangeSchema
    extra_notes_max_len: int
    max_upload_bytes: int


class FigurinePromptOptionsSchema(BaseModel):
    view_modes: list[FigurineChoiceSchema]
    styles: list[FigurineChoiceSchema]
    subject_scopes: list[FigurineChoiceSchema]
    pose_modes: list[FigurineChoiceSchema]
    defaults: dict[str, Any]
    extra_notes_max_len: int


class FigurineOptionsResponse(BaseModel):
    blender_available: bool
    reason: Optional[str] = None
    printer_profiles: list[FigurinePrinterProfileOptionSchema]
    base_modes: list[FigurineChoiceSchema]
    defaults: dict[str, Any]
    constraints: FigurineConstraintsSchema
    supported_extensions: list[str]
    prompt: FigurinePromptOptionsSchema


class FigurinePromptRequest(BaseModel):
    view_mode: str = FigurineViewMode.TURNAROUND_2X2.value
    style: str = FigurineStyle.RESIN_1_7.value
    subject_scope: str = FigurineSubjectScope.SINGLE_SUBJECT.value
    pose_mode: str = FigurinePoseMode.COMPACT_PRINT_FRIENDLY.value
    complete_cropped_lower: bool = True
    extra_notes: str = ""


class FigurinePromptResponse(BaseModel):
    prompt: str
    checklist: list[str]
    view_mode: str
    style: str
    subject_scope: str
    pose_mode: str
    complete_cropped_lower: bool
    extra_notes: str


class FigurineDimensionsSchema(BaseModel):
    x: float
    y: float
    z: float


class FigurinePrepareResponse(BaseModel):
    job_id: str
    printer_profile: str
    target_height_mm: float
    relief_strength: float
    relief_applied: bool
    add_base: bool
    base_mode: str
    base_diameter_mm: Optional[float] = None
    base_thickness_mm: float
    export_3mf: bool
    is_manifold: bool
    non_manifold_edges: int
    verts: int
    tris: int
    dimensions_mm: FigurineDimensionsSchema
    volume_cm3: float
    files: list[str]
    stl_url: str
    base_stl_url: Optional[str] = None
    glb_url: Optional[str] = None
    threemf_url: Optional[str] = None
    downloads: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    seconds: float


__all__ = [
    "FigurineChoiceSchema",
    "FigurineConstraintsSchema",
    "FigurineDimensionsSchema",
    "FigurineOptionsResponse",
    "FigurinePrepareResponse",
    "FigurinePrinterProfileOptionSchema",
    "FigurineProfileDefaultsSchema",
    "FigurinePromptOptionsSchema",
    "FigurinePromptRequest",
    "FigurinePromptResponse",
    "FigurineRangeSchema",
]
