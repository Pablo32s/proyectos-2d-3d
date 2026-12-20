"""Application DTOs isolating HTTP/UI boundaries from domain and infrastructure types."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from pro_studio.domain.game_creature import GameCreatureConfig


@dataclass(frozen=True)
class GeneratePromptCommand:
    """Input for the deterministic (optionally Gemini-enhanced) prompt builder."""

    entity_type: str
    description: str
    style: Optional[str] = None
    enhance: bool = False


@dataclass(frozen=True)
class GeneratePromptResponseDTO:
    """Serialized prompt response (`source` is `template` or `gemini`)."""

    entity_type: str
    prompt: str
    pose: str
    style: str
    source: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_type": self.entity_type,
            "prompt": self.prompt,
            "pose": self.pose,
            "style": self.style,
            "source": self.source,
        }


@dataclass(frozen=True)
class GenerateTurnaroundCommand:
    """Input for the optional Gemini 2x2 turnaround sheet generation."""

    entity_type: str
    description: str
    style: Optional[str] = None


@dataclass(frozen=True)
class GenerateTurnaroundResponseDTO:
    """Prompt used plus the generated turnaround image as a PNG data URL."""

    entity_type: str
    prompt: str
    image_data_url: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_type": self.entity_type,
            "prompt": self.prompt,
            "image_data_url": self.image_data_url,
        }


@dataclass(frozen=True)
class GameCreatureCommand:
    """Validated input for one `game_creature` pipeline execution."""

    primary_image: Any
    config: GameCreatureConfig
    extra_images: dict[str, Any] = field(default_factory=dict)
    turnaround_sheet: bool = True
    swap_left_right: bool = False
    remove_bg: bool = True
    source_filename: str = "upload"


@dataclass(frozen=True)
class GameCreatureResponseDTO:
    """Serialized response contract returned by POST /api/pro/game-creature."""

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
    fbx_url: Optional[str]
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

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "entity_type": self.entity_type,
            "target_engine": self.target_engine,
            "format": self.format,
            "filename": self.filename,
            "download_url": self.download_url,
            "low_poly_url": self.low_poly_url,
            "albedo_url": self.albedo_url,
            "normal_url": self.normal_url,
            "ao_url": self.ao_url,
            "fbx_url": self.fbx_url,
            "texture_source": self.texture_source,
            "roughness": self.roughness,
            "height_m": self.height_m,
            "high_poly_faces": self.high_poly_faces,
            "low_poly_faces": self.low_poly_faces,
            "quad_count": self.quad_count,
            "tri_count": self.tri_count,
            "triangle_equivalent": self.triangle_equivalent,
            "max_triangles": self.max_triangles,
            "within_triangle_budget": self.within_triangle_budget,
            "quad_ratio": self.quad_ratio,
            "is_watertight": self.is_watertight,
            "is_manifold": self.is_manifold,
            "seconds": self.seconds,
            "topology": dict(self.topology),
        }
