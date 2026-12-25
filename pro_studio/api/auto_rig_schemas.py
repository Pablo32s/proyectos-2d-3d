"""Pydantic response schemas for the isolated B3 creature auto-rigging API."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class AutoRigAvailabilitySchema(BaseModel):
    available: bool
    backend: str
    repo_dir: Optional[str] = None
    python_bin: Optional[str] = None
    scripts_found: list[str] = Field(default_factory=list)
    missing_items: list[str] = Field(default_factory=list)
    warning: Optional[str] = None


class AutoRigEngineOptionSchema(BaseModel):
    id: str
    label: str
    note: str


class AutoRigOptionsResponse(BaseModel):
    available: bool
    availability: AutoRigAvailabilitySchema
    default_engine: str
    engines: list[AutoRigEngineOptionSchema]
    supported_extensions: list[str]
    default_seed: int
    default_timeout_seconds: int
    max_upload_bytes: int


class AutoRigResponse(BaseModel):
    job_id: str
    filename: str
    glb_url: str
    joint_count: int
    skin_count: int
    target_engine: str
    backend_used: str
    skeleton_fbx_url: Optional[str] = None
    skin_fbx_url: Optional[str] = None
    warnings: list[str] = Field(default_factory=list)


__all__ = [
    "AutoRigAvailabilitySchema",
    "AutoRigEngineOptionSchema",
    "AutoRigOptionsResponse",
    "AutoRigResponse",
]
