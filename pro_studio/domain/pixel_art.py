"""Immutable domain VOs for the Pro 2D Pixel Art module (Fase 1: Bloques A + C)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Iterable, Optional

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.pixel_art_fx import NormalMapConfig
from pro_studio.domain.pixel_art_palettes import PALETTES, Palette

ALLOWED_PALETTE_COLORS: tuple[int, ...] = (8, 16, 32, 64)


class SpriteResolution(int, Enum):
    """Exact output grid sizes supported by the pixel-art cleaner."""

    R16 = 16
    R32 = 32
    R64 = 64
    R128 = 128

    @classmethod
    def parse(cls, value: Any) -> "SpriteResolution":
        if isinstance(value, cls):
            return value
        if isinstance(value, bool):
            raise ProValidationError("resolution must be one of 16, 32, 64, 128.")
        try:
            return cls(int(value))
        except (TypeError, ValueError) as exc:
            allowed = ", ".join(str(item.value) for item in cls)
            raise ProValidationError(f"resolution must be one of {allowed}.") from exc


class AssetCategory(str, Enum):
    """Sprite categories selecting canvas pivot placement only (not item/tileset types)."""

    CHARACTER_SIDE = "character_side"
    CHARACTER_TOPDOWN = "character_topdown"
    ITEM_PROP = "item_prop"

    @classmethod
    def parse(cls, value: Any) -> "AssetCategory":
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            allowed = ", ".join(item.value for item in cls)
            raise ProValidationError(f"category must be one of {allowed}.")
        try:
            return cls(value.strip().lower())
        except ValueError as exc:
            allowed = ", ".join(item.value for item in cls)
            raise ProValidationError(f"category must be one of {allowed}.") from exc

    @property
    def is_character(self) -> bool:
        return self in (AssetCategory.CHARACTER_SIDE, AssetCategory.CHARACTER_TOPDOWN)

    @property
    def pivot(self) -> dict[str, float]:
        """Pivot normalized to the frame: bottom-center for characters, center for items."""
        if self.is_character:
            return {"x": 0.5, "y": 1.0}
        return {"x": 0.5, "y": 0.5}

    @property
    def placement(self) -> str:
        return "bottom-center" if self.is_character else "center"


class DitheringMode(str, Enum):
    """Supported palette dithering modes (Bloque A)."""

    NONE = "none"
    FLOYD_STEINBERG = "floyd-steinberg"
    BAYER = "bayer"

    @classmethod
    def parse(cls, value: Any) -> "DitheringMode":
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            allowed = ", ".join(item.value for item in cls)
            raise ProValidationError(f"dithering must be one of {allowed}.")
        try:
            return cls(value.strip().lower())
        except ValueError as exc:
            allowed = ", ".join(item.value for item in cls)
            raise ProValidationError(f"dithering must be one of {allowed}.") from exc


class PalettePreset(str, Enum):
    """Palette source: adaptive quantization or a named preset palette."""

    ADAPTIVE = "adaptive"
    PICO8 = "pico8"
    GAMEBOY = "gameboy"
    ENDESGA32 = "endesga32"
    SNES = "snes"

    @classmethod
    def parse(cls, value: Any) -> "PalettePreset":
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            allowed = ["adaptive", *PALETTES.keys()]
            raise ProValidationError(f"palette must be one of {allowed}.")
        normalized = value.strip().lower().replace("-", "").replace("_", "").replace(" ", "")
        aliases = {
            "adaptive": cls.ADAPTIVE,
            "pico8": cls.PICO8,
            "gameboy": cls.GAMEBOY,
            "endesga32": cls.ENDESGA32,
            "snes": cls.SNES,
        }
        if normalized not in aliases:
            allowed = ["adaptive", *PALETTES.keys()]
            raise ProValidationError(f"palette must be one of {allowed}.")
        return aliases[normalized]

    @property
    def colors_count(self) -> Optional[int]:
        palette = self.resolved_palette
        return palette.size if palette is not None else None

    @property
    def resolved_palette(self) -> Optional[Palette]:
        if self is PalettePreset.ADAPTIVE:
            return None
        return PALETTES[self.value]


class AnimationName(str, Enum):
    IDLE = "idle"
    WALK = "walk"
    RUN = "run"

    @classmethod
    def parse(cls, value: Any) -> "AnimationName":
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            allowed = ", ".join(item.value for item in cls)
            raise ProValidationError(f"animation must be one of {allowed}.")
        try:
            return cls(value.strip().lower())
        except ValueError as exc:
            allowed = ", ".join(item.value for item in cls)
            raise ProValidationError(f"animation must be one of {allowed}.") from exc


CANONICAL_ANIMATION_ORDER: tuple[AnimationName, ...] = (
    AnimationName.IDLE,
    AnimationName.WALK,
    AnimationName.RUN,
)


@dataclass(frozen=True)
class AnimationSpec:
    """Frame count, playback speed and loop flag for one procedural animation."""

    name: AnimationName
    frames: int
    fps: int
    loop: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.name, AnimationName):
            raise ProValidationError("AnimationSpec.name must be an AnimationName.")
        if isinstance(self.frames, bool) or not isinstance(self.frames, int) or not (1 <= self.frames <= 16):
            raise ProValidationError("AnimationSpec.frames must be an integer between 1 and 16.")
        if isinstance(self.fps, bool) or not isinstance(self.fps, int) or not (1 <= self.fps <= 60):
            raise ProValidationError("AnimationSpec.fps must be an integer between 1 and 60.")
        if not isinstance(self.loop, bool):
            raise ProValidationError("AnimationSpec.loop must be a boolean.")


DEFAULT_ANIMATION_SPECS: dict[AnimationName, AnimationSpec] = {
    AnimationName.IDLE: AnimationSpec(AnimationName.IDLE, frames=4, fps=4, loop=True),
    AnimationName.WALK: AnimationSpec(AnimationName.WALK, frames=4, fps=8, loop=True),
    AnimationName.RUN: AnimationSpec(AnimationName.RUN, frames=4, fps=12, loop=True),
}


def _normalize_animations(value: Any) -> tuple[AnimationName, ...]:
    if isinstance(value, str):
        raw_items: Iterable[Any] = [part for part in value.split(",") if part.strip()]
    elif isinstance(value, (tuple, list, set, frozenset)):
        raw_items = value
    else:
        raise ProValidationError(
            "generate_animations must be a non-empty subset of idle, walk, run."
        )
    parsed = {AnimationName.parse(item) for item in raw_items}
    if not parsed:
        raise ProValidationError(
            "generate_animations must contain at least one of idle, walk, run."
        )
    return tuple(name for name in CANONICAL_ANIMATION_ORDER if name in parsed)


@dataclass(frozen=True)
class PixelArtConfig:
    """Validated configuration for one 2D Pixel Art processing job (Fase 1)."""

    resolution: SpriteResolution = SpriteResolution.R64
    category: AssetCategory = AssetCategory.CHARACTER_SIDE
    palette: PalettePreset = PalettePreset.ADAPTIVE
    colors: int = 32
    dithering: DitheringMode = DitheringMode.NONE
    outline_enabled: bool = False
    outline_darkest: bool = False
    alpha_threshold: int = 128
    generate_animations: tuple[AnimationName, ...] = CANONICAL_ANIMATION_ORDER
    static_only: bool = False
    normal_map: NormalMapConfig = NormalMapConfig()

    def __post_init__(self) -> None:
        if not isinstance(self.resolution, SpriteResolution):
            object.__setattr__(self, "resolution", SpriteResolution.parse(self.resolution))
        if not isinstance(self.category, AssetCategory):
            object.__setattr__(self, "category", AssetCategory.parse(self.category))
        if not isinstance(self.palette, PalettePreset):
            object.__setattr__(self, "palette", PalettePreset.parse(self.palette))
        if not isinstance(self.dithering, DitheringMode):
            object.__setattr__(self, "dithering", DitheringMode.parse(self.dithering))
        if (
            isinstance(self.colors, bool)
            or not isinstance(self.colors, int)
            or self.colors not in ALLOWED_PALETTE_COLORS
        ):
            allowed = ", ".join(str(value) for value in ALLOWED_PALETTE_COLORS)
            raise ProValidationError(f"colors must be one of {allowed}.")
        if not isinstance(self.outline_enabled, bool):
            raise ProValidationError("outline_enabled must be a boolean.")
        if not isinstance(self.outline_darkest, bool):
            raise ProValidationError("outline_darkest must be a boolean.")
        if not isinstance(self.static_only, bool):
            raise ProValidationError("static_only must be a boolean.")
        if not isinstance(self.normal_map, NormalMapConfig):
            raise ProValidationError("normal_map must be a NormalMapConfig.")
        if (
            isinstance(self.alpha_threshold, bool)
            or not isinstance(self.alpha_threshold, int)
            or not (1 <= self.alpha_threshold <= 255)
        ):
            raise ProValidationError("alpha_threshold must be an integer between 1 and 255.")
        if self.static_only:
            object.__setattr__(self, "generate_animations", ())
        else:
            object.__setattr__(self, "generate_animations", _normalize_animations(self.generate_animations))

    @property
    def size(self) -> int:
        return int(self.resolution.value)

    @property
    def pivot(self) -> dict[str, float]:
        return self.category.pivot

    @property
    def palette_colors(self) -> int:
        """Effective palette entry count (preset size or adaptive target colors)."""
        preset_count = self.palette.colors_count
        return int(preset_count) if preset_count is not None else int(self.colors)

    @property
    def resolved_palette(self) -> Optional[Palette]:
        return self.palette.resolved_palette

    @property
    def animation_specs(self) -> tuple[AnimationSpec, ...]:
        return tuple(DEFAULT_ANIMATION_SPECS[name] for name in self.generate_animations)


__all__ = [
    "ALLOWED_PALETTE_COLORS",
    "CANONICAL_ANIMATION_ORDER",
    "DEFAULT_ANIMATION_SPECS",
    "AnimationName",
    "AnimationSpec",
    "AssetCategory",
    "DitheringMode",
    "PalettePreset",
    "PixelArtConfig",
    "SpriteResolution",
]
