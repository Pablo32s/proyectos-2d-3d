"""Pure domain value objects for B2 modular humanoids (Phase 1 + Phase 2 MPFB2).

Strictly CPU/stdlib only: zero imports of bpy, torch, hy3dgen, or trimesh.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Mapping

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.humanoid_vos import (
    ALLOWED_ACCESSORY_EXTENSIONS,
    DEFAULT_ACCENT_HEX,
    DEFAULT_HAIR_PRESET,
    DEFAULT_OUTFIT_PRESET,
    DEFAULT_PRIMARY_HEX,
    DEFAULT_SECONDARY_HEX,
    AccessoryPresetInfo,
    HumanoidSocket,
    SocketAccessoryBinding,
    TeamColorPalette,
    WardrobePresetInfo,
    hex_to_rgb_tuple,
    normalize_socket_bindings,
    validate_hex_color,
    validate_preset_slug,
)

MORPH_MIN = 0.0
MORPH_MAX = 1.0
HEIGHT_MIN_M = 1.2
HEIGHT_MAX_M = 2.2
ALLOWED_HUMANOID_FILENAMES: frozenset[str] = frozenset({"humanoid.glb", "humanoid.fbx"})

_RIG_PRESET_ALIASES: dict[str, str] = {
    "rigify_game": "game_engine",
}


def _validate_float_in_range(name: str, value: Any, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProValidationError(f"{name} must be a number.")
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ProValidationError(f"{name} must be finite.")
    if not (lo <= parsed <= hi):
        raise ProValidationError(f"{name} must be between {lo} and {hi}.")
    return parsed


def _validate_non_negative_int(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProValidationError(f"{name} must be an integer.")
    if value < 0:
        raise ProValidationError(f"{name} must be >= 0.")
    return value


def _validate_str_tuple(name: str, raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, (list, tuple)):
        raise ProValidationError(f"{name} metric must be a list of strings.")
    cleaned: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise ProValidationError(f"Each {name} entry must be a string.")
        text = item.strip()
        if text:
            cleaned.append(text)
    return tuple(cleaned)


class HumanoidRigType(str, Enum):
    """Verified standard built-in rigs shipped with bl_ext.blender_org.mpfb, plus none."""

    NONE = "none"
    GAME_ENGINE = "game_engine"
    GAME_ENGINE_WITH_BREAST = "game_engine_with_breast"
    MIXAMO = "mixamo"
    MIXAMO_UNITY = "mixamo_unity"
    DEFAULT = "default"
    DEFAULT_NO_TOES = "default_no_toes"
    CMU_MB = "cmu_mb"
    OPENPOSE = "openpose"

    @classmethod
    def parse(cls, value: Any) -> "HumanoidRigType":
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise ProValidationError("rig_type must be a string.")
        normalized = value.strip().lower()
        try:
            return cls(normalized)
        except ValueError as exc:
            allowed = [item.value for item in cls]
            raise ProValidationError(f"rig_type must be one of {allowed}.") from exc

    @classmethod
    def parse_with_aliases(cls, value: Any) -> "HumanoidRigType":
        """Parse a rig identifier accepting Phase 2 spec aliases like ``rigify_game``."""
        if isinstance(value, str):
            alias = _RIG_PRESET_ALIASES.get(value.strip().lower())
            if alias is not None:
                return cls(alias)
        return cls.parse(value)

    @property
    def label(self) -> str:
        return _RIG_LABELS[self]


_RIG_LABELS: dict[HumanoidRigType, str] = {
    HumanoidRigType.NONE: "No rig (mesh only)",
    HumanoidRigType.GAME_ENGINE: "Game Engine (53 bones)",
    HumanoidRigType.GAME_ENGINE_WITH_BREAST: "Game Engine (with breast bones)",
    HumanoidRigType.MIXAMO: "Mixamo",
    HumanoidRigType.MIXAMO_UNITY: "Mixamo (Unity)",
    HumanoidRigType.DEFAULT: "MPFB2 Default",
    HumanoidRigType.DEFAULT_NO_TOES: "MPFB2 Default (no toes)",
    HumanoidRigType.CMU_MB: "CMU MotionBuilder",
    HumanoidRigType.OPENPOSE: "OpenPose",
}


class HumanoidTargetEngine(str, Enum):
    """Target engine export presets supported by the humanoid pipeline."""

    UNIVERSAL_GLB = "universal_glb"
    GODOT = "godot"
    UNITY = "unity"

    @classmethod
    def parse(cls, value: Any) -> "HumanoidTargetEngine":
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise ProValidationError("target_engine must be a string.")
        normalized = value.strip().lower()
        try:
            return cls(normalized)
        except ValueError as exc:
            allowed = [item.value for item in cls]
            raise ProValidationError(f"target_engine must be one of {allowed}.") from exc


@dataclass(frozen=True)
class HumanoidMorphology:
    """Validated MPFB2 macro morphology parameters and target metric height."""

    gender: float = 0.5
    age: float = 0.5
    muscle: float = 0.5
    weight: float = 0.5
    proportions: float = 0.5
    height_m: float = 1.75

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "gender", _validate_float_in_range("gender", self.gender, MORPH_MIN, MORPH_MAX)
        )
        object.__setattr__(
            self, "age", _validate_float_in_range("age", self.age, MORPH_MIN, MORPH_MAX)
        )
        object.__setattr__(
            self, "muscle", _validate_float_in_range("muscle", self.muscle, MORPH_MIN, MORPH_MAX)
        )
        object.__setattr__(
            self, "weight", _validate_float_in_range("weight", self.weight, MORPH_MIN, MORPH_MAX)
        )
        object.__setattr__(
            self,
            "proportions",
            _validate_float_in_range("proportions", self.proportions, MORPH_MIN, MORPH_MAX),
        )
        object.__setattr__(
            self,
            "height_m",
            _validate_float_in_range("height_m", self.height_m, HEIGHT_MIN_M, HEIGHT_MAX_M),
        )

    def to_macro_dict(self) -> dict[str, float]:
        return {
            "gender": self.gender,
            "age": self.age,
            "muscle": self.muscle,
            "weight": self.weight,
            "proportions": self.proportions,
        }


@dataclass(frozen=True)
class HumanoidSpec:
    """Complete immutable specification for generating a Phase 1/2 modular humanoid asset."""

    morphology: HumanoidMorphology = field(default_factory=HumanoidMorphology)
    rig_type: HumanoidRigType = HumanoidRigType.GAME_ENGINE
    target_engine: HumanoidTargetEngine = HumanoidTargetEngine.UNIVERSAL_GLB
    export_fbx: bool = False
    outfit_preset: str = DEFAULT_OUTFIT_PRESET
    hair_preset: str = DEFAULT_HAIR_PRESET
    team_colors: TeamColorPalette = field(default_factory=TeamColorPalette)
    socket_accessories: tuple[SocketAccessoryBinding, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.morphology, HumanoidMorphology):
            raise ProValidationError("morphology must be a HumanoidMorphology instance.")
        if not isinstance(self.rig_type, HumanoidRigType):
            raise ProValidationError("rig_type must be a HumanoidRigType.")
        if not isinstance(self.target_engine, HumanoidTargetEngine):
            raise ProValidationError("target_engine must be a HumanoidTargetEngine.")
        if not isinstance(self.export_fbx, bool):
            raise ProValidationError("export_fbx must be a boolean.")
        object.__setattr__(
            self, "outfit_preset", validate_preset_slug("outfit_preset", self.outfit_preset)
        )
        object.__setattr__(
            self, "hair_preset", validate_preset_slug("hair_preset", self.hair_preset)
        )
        if not isinstance(self.team_colors, TeamColorPalette):
            raise ProValidationError("team_colors must be a TeamColorPalette instance.")
        object.__setattr__(
            self,
            "socket_accessories",
            normalize_socket_bindings(self.socket_accessories),
        )

    @property
    def socket_accessories_map(self) -> dict[str, Path]:
        return {binding.socket.value: binding.asset_path for binding in self.socket_accessories}

    def to_worker_config(self) -> dict[str, Any]:
        return {
            "macro": self.morphology.to_macro_dict(),
            "height_m": self.morphology.height_m,
            "rig_type": self.rig_type.value,
            "target_engine": self.target_engine.value,
            "export_fbx": self.export_fbx,
            "outfit_preset": self.outfit_preset,
            "hair_preset": self.hair_preset,
            "team_colors": self.team_colors.to_dict(),
            "socket_accessories": {
                binding.socket.value: str(binding.asset_path)
                for binding in self.socket_accessories
            },
        }


@dataclass(frozen=True)
class HumanoidMetrics:
    """Validated export metrics reported by the MPFB2 Blender worker."""

    verts: int
    tris: int
    bones: int
    height_m: float
    rig_type: str
    files: tuple[str, ...]
    warnings: tuple[str, ...] = ()
    outfit_preset: str = DEFAULT_OUTFIT_PRESET
    hair_preset: str = DEFAULT_HAIR_PRESET
    wardrobe_pieces: tuple[str, ...] = ()
    cloth_pin_meshes: tuple[str, ...] = ()
    attached_sockets: tuple[str, ...] = ()
    bake_team_colors: bool = False
    bone_names: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "verts", _validate_non_negative_int("verts", self.verts))
        object.__setattr__(self, "tris", _validate_non_negative_int("tris", self.tris))
        object.__setattr__(self, "bones", _validate_non_negative_int("bones", self.bones))
        object.__setattr__(
            self, "height_m", _validate_float_in_range("height_m", self.height_m, 0.01, 10.0)
        )
        if not isinstance(self.rig_type, str) or not self.rig_type.strip():
            raise ProValidationError("rig_type metric must be a non-empty string.")
        rig_norm = HumanoidRigType.parse(self.rig_type).value
        object.__setattr__(self, "rig_type", rig_norm)
        if not isinstance(self.files, (tuple, list)) or not self.files:
            raise ProValidationError("files metric must contain at least one exported filename.")
        cleaned: list[str] = []
        for entry in self.files:
            if (
                not isinstance(entry, str)
                or not entry
                or "/" in entry
                or "\\" in entry
                or ".." in entry
                or entry not in ALLOWED_HUMANOID_FILENAMES
            ):
                raise ProValidationError(f"Unsupported exported humanoid filename: {entry!r}")
            if entry not in cleaned:
                cleaned.append(entry)
        if "humanoid.glb" not in cleaned:
            raise ProValidationError("Exported humanoid metrics must include 'humanoid.glb'.")
        object.__setattr__(self, "files", tuple(cleaned))
        object.__setattr__(self, "warnings", _validate_str_tuple("warnings", self.warnings))
        object.__setattr__(
            self, "outfit_preset", validate_preset_slug("outfit_preset", self.outfit_preset)
        )
        object.__setattr__(
            self, "hair_preset", validate_preset_slug("hair_preset", self.hair_preset)
        )
        object.__setattr__(
            self, "wardrobe_pieces", _validate_str_tuple("wardrobe_pieces", self.wardrobe_pieces)
        )
        object.__setattr__(
            self, "cloth_pin_meshes", _validate_str_tuple("cloth_pin_meshes", self.cloth_pin_meshes)
        )
        object.__setattr__(
            self, "attached_sockets", _validate_str_tuple("attached_sockets", self.attached_sockets)
        )
        if not isinstance(self.bake_team_colors, bool):
            raise ProValidationError("bake_team_colors metric must be a boolean.")
        object.__setattr__(
            self, "bone_names", _validate_str_tuple("bone_names", self.bone_names)
        )

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "HumanoidMetrics":
        if not isinstance(payload, Mapping):
            raise ProValidationError("Worker metrics payload must be a JSON object.")
        required = ("verts", "tris", "bones", "height_m", "rig_type", "files")
        missing = [key for key in required if key not in payload]
        if missing:
            raise ProValidationError(f"Worker metrics missing keys: {missing}.")
        raw_files = payload["files"]
        files_tuple = tuple(raw_files) if isinstance(raw_files, (list, tuple)) else ()
        raw_warnings = payload.get("warnings", ())
        if not isinstance(raw_warnings, (list, tuple)):
            raise ProValidationError("Worker metrics 'warnings' must be a list of strings.")
        raw_bake = payload.get("bake_team_colors", False)
        if not isinstance(raw_bake, bool):
            raise ProValidationError("Worker metrics 'bake_team_colors' must be a boolean.")
        return cls(
            verts=payload["verts"],
            tris=payload["tris"],
            bones=payload["bones"],
            height_m=payload["height_m"],
            rig_type=payload["rig_type"],
            files=files_tuple,
            warnings=tuple(raw_warnings),
            outfit_preset=payload.get("outfit_preset", DEFAULT_OUTFIT_PRESET),
            hair_preset=payload.get("hair_preset", DEFAULT_HAIR_PRESET),
            wardrobe_pieces=tuple(payload.get("wardrobe_pieces", ()))
            if isinstance(payload.get("wardrobe_pieces", ()), (list, tuple))
            else payload.get("wardrobe_pieces"),  # type: ignore[arg-type]
            cloth_pin_meshes=tuple(payload.get("cloth_pin_meshes", ()))
            if isinstance(payload.get("cloth_pin_meshes", ()), (list, tuple))
            else payload.get("cloth_pin_meshes"),  # type: ignore[arg-type]
            attached_sockets=tuple(payload.get("attached_sockets", ()))
            if isinstance(payload.get("attached_sockets", ()), (list, tuple))
            else payload.get("attached_sockets"),  # type: ignore[arg-type]
            bake_team_colors=raw_bake,
            bone_names=tuple(payload.get("bone_names", ()))
            if isinstance(payload.get("bone_names", ()), (list, tuple))
            else payload.get("bone_names"),  # type: ignore[arg-type]
        )


__all__ = [
    "ALLOWED_ACCESSORY_EXTENSIONS",
    "ALLOWED_HUMANOID_FILENAMES",
    "AccessoryPresetInfo",
    "DEFAULT_ACCENT_HEX",
    "DEFAULT_HAIR_PRESET",
    "DEFAULT_OUTFIT_PRESET",
    "DEFAULT_PRIMARY_HEX",
    "DEFAULT_SECONDARY_HEX",
    "HEIGHT_MAX_M",
    "HEIGHT_MIN_M",
    "HumanoidMetrics",
    "HumanoidMorphology",
    "HumanoidRigType",
    "HumanoidSocket",
    "HumanoidSpec",
    "HumanoidTargetEngine",
    "MORPH_MAX",
    "MORPH_MIN",
    "SocketAccessoryBinding",
    "TeamColorPalette",
    "WardrobePresetInfo",
    "hex_to_rgb_tuple",
    "normalize_socket_bindings",
    "validate_hex_color",
    "validate_preset_slug",
]
