"""Immutable `game_creature` pipeline configuration, PBR bake contracts and artifacts.

All value objects are ``frozen=True`` and validate their invariants at construction.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.game_presets import EntityPreset, ExportSettings, EntityType, preset_for
from studio.domain.value_objects import OctreeResolution

GAME_CREATURE_CHROMA_BOOST: float = 1.15
MIN_HEIGHT_M: float = 0.05
MAX_HEIGHT_M: float = 20.0


class RoughnessStyle(str, Enum):
    """Base PBR roughness presets (GAME_READY_SPEC §4)."""

    STYLIZED = "stylized"
    PLASTIC_LEATHER = "plastic_leather"

    @classmethod
    def parse(cls, value: str) -> "RoughnessStyle":
        if not isinstance(value, str):
            raise ProValidationError("roughness_style must be a string.")
        try:
            return cls(value.lower().strip())
        except ValueError as exc:
            allowed = sorted(item.value for item in cls)
            raise ProValidationError(f"roughness_style must be one of {allowed}.") from exc

    @property
    def roughness(self) -> float:
        """0.55 estilizado / 0.45 plastico-cuero."""
        return 0.55 if self is RoughnessStyle.STYLIZED else 0.45


class TextureSource(str, Enum):
    """Albedo source: Free 4-view Blender projection or Hunyuan3D-Paint."""

    BLENDER_4VIEW = "blender_4view"
    HUNYUAN_PAINT = "hunyuan_paint"

    @classmethod
    def parse(cls, value: str) -> "TextureSource":
        if not isinstance(value, str):
            raise ProValidationError("texture_source must be a string.")
        try:
            return cls(value.lower().strip())
        except ValueError as exc:
            allowed = sorted(item.value for item in cls)
            raise ProValidationError(f"texture_source must be one of {allowed}.") from exc


@dataclass(frozen=True)
class PbrBakeConfig:
    """Cycles CPU High-to-Low PBR bake parameters (GAME_READY_SPEC §4)."""

    normal_map_size: int = 2048
    ao_map_size: int = 2048
    ao_samples: int = 16
    cage_extrusion: float = 0.02
    max_ray_distance: float = 0.05

    def __post_init__(self) -> None:
        for name in ("normal_map_size", "ao_map_size"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or not (256 <= value <= 8192):
                raise ProValidationError(f"PbrBakeConfig.{name} must be an integer between 256 and 8192.")
        if isinstance(self.ao_samples, bool) or not isinstance(self.ao_samples, int) or not (1 <= self.ao_samples <= 512):
            raise ProValidationError("PbrBakeConfig.ao_samples must be an integer between 1 and 512.")
        if isinstance(self.cage_extrusion, bool) or not isinstance(self.cage_extrusion, (int, float)) or not (0.001 <= float(self.cage_extrusion) <= 1.0):
            raise ProValidationError("PbrBakeConfig.cage_extrusion must be between 0.001 and 1.0.")
        if isinstance(self.max_ray_distance, bool) or not isinstance(self.max_ray_distance, (int, float)) or not (0.001 <= float(self.max_ray_distance) <= 2.0):
            raise ProValidationError("PbrBakeConfig.max_ray_distance must be between 0.001 and 2.0.")


@dataclass(frozen=True)
class GameCreatureConfig:
    """Validated configuration for one `game_creature` generation job."""

    entity_type: EntityType
    export: ExportSettings = field(default_factory=ExportSettings)
    target_quads: Optional[int] = None
    height_m: float = 1.0
    roughness_style: RoughnessStyle = RoughnessStyle.STYLIZED
    texture_source: TextureSource = TextureSource.BLENDER_4VIEW
    resolution: OctreeResolution = field(default_factory=lambda: OctreeResolution(448))
    steps: int = 30
    guidance_scale: float = 5.5
    seed: int = 1234
    pbr: PbrBakeConfig = field(default_factory=PbrBakeConfig)

    def __post_init__(self) -> None:
        if not isinstance(self.entity_type, EntityType):
            raise ProValidationError("GameCreatureConfig.entity_type must be an EntityType.")
        if not isinstance(self.export, ExportSettings):
            raise ProValidationError("GameCreatureConfig.export must be an ExportSettings.")
        preset = preset_for(self.entity_type)
        quads = preset.default_quads if self.target_quads is None else self.target_quads
        if isinstance(quads, bool) or not isinstance(quads, int):
            raise ProValidationError("target_quads must be an integer.")
        if not (preset.min_quads <= quads <= preset.max_quads):
            raise ProValidationError(
                f"target_quads must be between {preset.min_quads} and {preset.max_quads} "
                f"for entity_type='{self.entity_type.value}'."
            )
        object.__setattr__(self, "target_quads", quads)
        if isinstance(self.height_m, bool) or not isinstance(self.height_m, (int, float)):
            raise ProValidationError("height_m must be numeric.")
        if not (MIN_HEIGHT_M <= float(self.height_m) <= MAX_HEIGHT_M):
            raise ProValidationError(
                f"height_m must be between {MIN_HEIGHT_M} and {MAX_HEIGHT_M} meters."
            )
        object.__setattr__(self, "height_m", float(self.height_m))
        if not isinstance(self.roughness_style, RoughnessStyle):
            raise ProValidationError("roughness_style must be a RoughnessStyle.")
        if not isinstance(self.texture_source, TextureSource):
            raise ProValidationError("texture_source must be a TextureSource.")
        if not isinstance(self.resolution, OctreeResolution):
            raise ProValidationError("resolution must be an OctreeResolution.")
        if isinstance(self.steps, bool) or not isinstance(self.steps, int) or not (1 <= self.steps <= 60):
            raise ProValidationError("steps must be an integer between 1 and 60.")
        if isinstance(self.guidance_scale, bool) or not isinstance(self.guidance_scale, (int, float)) or not (1.0 <= float(self.guidance_scale) <= 15.0):
            raise ProValidationError("guidance_scale must be between 1.0 and 15.0.")
        if isinstance(self.seed, bool) or not isinstance(self.seed, int) or self.seed < 0:
            raise ProValidationError("seed must be a non-negative integer.")
        if not isinstance(self.pbr, PbrBakeConfig):
            raise ProValidationError("pbr must be a PbrBakeConfig.")

    @property
    def preset(self) -> EntityPreset:
        return preset_for(self.entity_type)

    @property
    def target_engine(self):
        return self.export.target_engine

    @property
    def export_fbx(self) -> bool:
        return self.export.export_fbx


@dataclass(frozen=True)
class AlbedoProjectionRequest:
    """Inputs for the 4-view orthographic albedo projection (Free Blender script)."""

    low_poly_path: Path
    views_dir: Path
    prefix: str
    out_projected_blend_path: Path
    out_albedo_png_path: Path
    bake_res: int = 2048
    chroma_boost: float = GAME_CREATURE_CHROMA_BOOST

    def __post_init__(self) -> None:
        for name in (
            "low_poly_path", "views_dir", "out_projected_blend_path", "out_albedo_png_path"
        ):
            if not isinstance(getattr(self, name), Path):
                raise ProValidationError(f"AlbedoProjectionRequest.{name} must be a Path.")
        if not isinstance(self.prefix, str) or not self.prefix.strip() or "/" in self.prefix or "\\" in self.prefix:
            raise ProValidationError("AlbedoProjectionRequest.prefix must be a safe non-empty string.")
        if isinstance(self.bake_res, bool) or not isinstance(self.bake_res, int) or not (256 <= self.bake_res <= 8192):
            raise ProValidationError("AlbedoProjectionRequest.bake_res must be between 256 and 8192.")
        if isinstance(self.chroma_boost, bool) or not isinstance(self.chroma_boost, (int, float)) or not (0.5 <= float(self.chroma_boost) <= 2.0):
            raise ProValidationError("AlbedoProjectionRequest.chroma_boost must be between 0.5 and 2.0.")


@dataclass(frozen=True)
class PaintArtifacts:
    """Outputs of the optional Hunyuan3D-Paint texture source."""

    painted_mesh_path: Path
    albedo_png_path: Optional[Path] = None


@dataclass(frozen=True)
class PbrBakeRequest:
    """Inputs for the Pro headless Blender high-to-low PBR bake + export step."""

    high_poly_path: Path
    albedo_png_path: Path
    out_glb_path: Path
    out_normal_png_path: Path
    out_ao_png_path: Path
    projected_blend_path: Optional[Path] = None
    low_poly_path: Optional[Path] = None
    out_fbx_path: Optional[Path] = None
    roughness: float = 0.55
    height_m: float = 1.0
    pbr: PbrBakeConfig = field(default_factory=PbrBakeConfig)

    def __post_init__(self) -> None:
        for name in (
            "high_poly_path", "albedo_png_path", "out_glb_path",
            "out_normal_png_path", "out_ao_png_path",
        ):
            if not isinstance(getattr(self, name), Path):
                raise ProValidationError(f"PbrBakeRequest.{name} must be a Path.")
        if self.projected_blend_path is None and self.low_poly_path is None:
            raise ProValidationError(
                "PbrBakeRequest requires either projected_blend_path or low_poly_path."
            )
        for name in ("projected_blend_path", "low_poly_path", "out_fbx_path"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, Path):
                raise ProValidationError(f"PbrBakeRequest.{name} must be a Path or None.")
        if isinstance(self.roughness, bool) or not isinstance(self.roughness, (int, float)) or not (0.0 <= float(self.roughness) <= 1.0):
            raise ProValidationError("PbrBakeRequest.roughness must be between 0.0 and 1.0.")
        if isinstance(self.height_m, bool) or not isinstance(self.height_m, (int, float)) or not (MIN_HEIGHT_M <= float(self.height_m) <= MAX_HEIGHT_M):
            raise ProValidationError("PbrBakeRequest.height_m must be between 0.05 and 20.0 meters.")
        if not isinstance(self.pbr, PbrBakeConfig):
            raise ProValidationError("PbrBakeRequest.pbr must be a PbrBakeConfig.")


@dataclass(frozen=True)
class PbrBakeArtifacts:
    """Verified outputs produced by the headless Blender PBR bake + export step."""

    glb_path: Path
    normal_map_path: Path
    ao_map_path: Path
    fbx_path: Optional[Path] = None
