"""Game-ready presets: target engines, export settings and per-entity triangle budgets.

Implements GAME_READY_SPEC §2 (isolated modes), §3 (target_engine export standard)
and §4 (triangle budgets + per-entity poses) as immutable value objects.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional

from pro_studio.domain.errors import ProValidationError


class TargetEngine(str, Enum):
    """Game engine export presets built on the universal `.glb` (glTF 2.0) standard."""

    UNIVERSAL_GLB = "universal_glb"
    GODOT = "godot"
    UNITY = "unity"
    UNREAL = "unreal"

    @classmethod
    def parse(cls, value: str) -> "TargetEngine":
        if not isinstance(value, str):
            raise ProValidationError("target_engine must be a string.")
        try:
            return cls(value.lower().strip())
        except ValueError as exc:
            allowed = sorted(item.value for item in cls)
            raise ProValidationError(f"target_engine must be one of {allowed}.") from exc

    @property
    def primary_format(self) -> str:
        """Universal primary export format for every target engine."""
        return "glb"

    @property
    def supports_optional_fbx(self) -> bool:
        """Only Unity and Unreal accept the optional `.fbx` companion export."""
        return self in {TargetEngine.UNITY, TargetEngine.UNREAL}


class EntityType(str, Enum):
    """`game_creature` entity categories with their injected pose clauses (GAME_READY_SPEC §4)."""

    CREATURE = "creature"
    ANIMAL = "animal"
    PROP = "prop"

    @classmethod
    def parse(cls, value: str) -> "EntityType":
        if not isinstance(value, str):
            raise ProValidationError("entity_type must be a string.")
        normalized = value.lower().strip()
        aliases = {"creature": cls.CREATURE, "criatura": cls.CREATURE,
                   "animal": cls.ANIMAL, "prop": cls.PROP, "objeto": cls.PROP}
        if normalized not in aliases:
            raise ProValidationError(
                "entity_type must be one of ['animal', 'creature', 'prop']."
            )
        return aliases[normalized]

    @property
    def prompt_noun(self) -> str:
        """English noun injected into the turnaround template as `{entity_type}`."""
        return self.value

    @property
    def pose_clause(self) -> str:
        """Verbatim pose clause injected as `{pose_from_entity_type}`."""
        return _ENTITY_POSES[self]

    @property
    def preset(self) -> "EntityPreset":
        return ENTITY_PRESETS[self]


_ENTITY_POSES: dict[EntityType, str] = {
    EntityType.CREATURE: (
        "neutral symmetrical standing pose with limbs, tail, and accessories "
        "clearly separated from the torso"
    ),
    EntityType.ANIMAL: (
        "neutral standing quadruped pose with all four legs clearly separated "
        "and visible from every angle"
    ),
    EntityType.PROP: (
        "centered symmetrical neutral orientation, floating cleanly with no "
        "ground contact shadows"
    ),
}


@dataclass(frozen=True)
class EntityPreset:
    """Immutable triangle budget + default scale preset for one entity type."""

    entity_type: EntityType
    min_quads: int
    max_quads: int
    default_quads: int
    max_triangles: int
    default_height_m: float = 1.0

    def __post_init__(self) -> None:
        if not isinstance(self.entity_type, EntityType):
            raise ProValidationError("EntityPreset.entity_type must be an EntityType.")
        for name in ("min_quads", "max_quads", "default_quads", "max_triangles"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ProValidationError(f"EntityPreset.{name} must be a positive integer.")
        if self.min_quads > self.max_quads:
            raise ProValidationError("EntityPreset.min_quads must be <= max_quads.")
        if not (self.min_quads <= self.default_quads <= self.max_quads):
            raise ProValidationError("EntityPreset.default_quads must be within [min_quads, max_quads].")
        if isinstance(self.default_height_m, bool) or not isinstance(self.default_height_m, (int, float)):
            raise ProValidationError("EntityPreset.default_height_m must be numeric.")
        if not (0.05 <= float(self.default_height_m) <= 20.0):
            raise ProValidationError("EntityPreset.default_height_m must be between 0.05 and 20.0 m.")


# GAME_READY_SPEC §4: creature/animal 5000..6000 quads (~10k-12k tris), prop 1500..2000 quads (~3k-4k tris).
ENTITY_PRESETS: dict[EntityType, EntityPreset] = {
    EntityType.CREATURE: EntityPreset(
        entity_type=EntityType.CREATURE,
        min_quads=5000,
        max_quads=6000,
        default_quads=5500,
        max_triangles=12000,
    ),
    EntityType.ANIMAL: EntityPreset(
        entity_type=EntityType.ANIMAL,
        min_quads=5000,
        max_quads=6000,
        default_quads=5500,
        max_triangles=12000,
    ),
    EntityType.PROP: EntityPreset(
        entity_type=EntityType.PROP,
        min_quads=1500,
        max_quads=2000,
        default_quads=1750,
        max_triangles=4000,
    ),
}


def preset_for(entity_type: EntityType) -> EntityPreset:
    """Return the immutable preset bound to ``entity_type``."""
    if not isinstance(entity_type, EntityType):
        raise ProValidationError("entity_type must be an EntityType.")
    return ENTITY_PRESETS[entity_type]


@dataclass(frozen=True)
class ExportSettings:
    """Immutable export contract for one game_creature asset."""

    target_engine: TargetEngine = TargetEngine.UNIVERSAL_GLB
    export_fbx: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.target_engine, TargetEngine):
            raise ProValidationError("ExportSettings.target_engine must be a TargetEngine.")
        if not isinstance(self.export_fbx, bool):
            raise ProValidationError("ExportSettings.export_fbx must be a boolean.")
        if self.export_fbx and not self.target_engine.supports_optional_fbx:
            raise ProValidationError(
                "FBX export is only available for the 'unity' and 'unreal' target engines."
            )
