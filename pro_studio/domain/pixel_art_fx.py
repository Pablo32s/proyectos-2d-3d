"""Immutable domain VOs for 2D Normal Maps and Indexed Palette Skins (Pixel Art Fase 2)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.pixel_art_palettes import PALETTES, Palette

MIN_NORMAL_STRENGTH: float = 0.2
MAX_NORMAL_STRENGTH: float = 8.0
DEFAULT_NORMAL_STRENGTH: float = 2.0
DEFAULT_NORMAL_BEVEL_WEIGHT: float = 0.65

_HEX_COLOR_RE = re.compile(r"^#?[0-9a-fA-F]{6}$")
_SKIN_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


def normalize_hex_color(value: Any) -> str:
    """Validate and normalize a 6-digit hex color string to lowercase `#rrggbb`."""
    if not isinstance(value, str):
        raise ProValidationError(f"Color must be a hex string like '#ff00aa' (got {type(value).__name__}).")
    cleaned = value.strip()
    if not _HEX_COLOR_RE.match(cleaned):
        raise ProValidationError(f"Invalid hex color '{value}'. Expected '#rrggbb'.")
    digits = cleaned[1:] if cleaned.startswith("#") else cleaned
    return f"#{digits.lower()}"


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    """Convert a validated `#rrggbb` color to an `(r, g, b)` integer tuple."""
    normalized = normalize_hex_color(value)
    return (
        int(normalized[1:3], 16),
        int(normalized[3:5], 16),
        int(normalized[5:7], 16),
    )


def rgb_to_hex(color: tuple[int, int, int]) -> str:
    """Format an `(r, g, b)` integer tuple as lowercase `#rrggbb`."""
    if (
        not isinstance(color, tuple)
        or len(color) != 3
        or any(isinstance(c, bool) or not isinstance(c, int) or not (0 <= c <= 255) for c in color)
    ):
        raise ProValidationError(f"Invalid RGB tuple: {color!r}")
    return f"#{color[0]:02x}{color[1]:02x}{color[2]:02x}"


def validate_skin_slug(value: Any) -> str:
    """Validate a filesystem-safe lowercase skin slug (`[a-z0-9][a-z0-9_-]{0,31}`)."""
    if not isinstance(value, str):
        raise ProValidationError("skin_name must be a string.")
    normalized = value.strip().lower().replace(" ", "_")
    if not _SKIN_SLUG_RE.match(normalized):
        raise ProValidationError(
            "skin_name must be 1-32 lowercase alphanumeric, '_' or '-' characters."
        )
    return normalized


def _palette(name: str, hex_colors: tuple[str, ...]) -> Palette:
    return Palette(name=name, colors=tuple(hex_to_rgb(c) for c in hex_colors))


# Curated 1-click RPG/game skin ramps (ordered dark -> light, unique RGB entries).
SKIN_PRESETS: dict[str, Palette] = {
    "fire": _palette(
        "Fire / Ember",
        ("#2a0808", "#5c1313", "#9b2217", "#d94814", "#f97316", "#facc15", "#fef08a", "#fffbeb"),
    ),
    "ice": _palette(
        "Ice / Frost",
        ("#0c192c", "#163554", "#1d5b8c", "#2e8bc0", "#5bc0eb", "#9be7ff", "#d4f5ff", "#f4fcff"),
    ),
    "poison": _palette(
        "Poison / Venom",
        ("#112113", "#1e3f20", "#2f6b2f", "#4ea832", "#84cc16", "#bef264", "#d9f99d", "#f7fee7"),
    ),
    "shadow": _palette(
        "Shadow / Void",
        ("#0f0a1a", "#22163b", "#3b2366", "#5b3299", "#7e4ec7", "#a779e9", "#d2b8ff", "#f2e8ff"),
    ),
    "gold": _palette(
        "Gold / Royal",
        ("#291b06", "#52370b", "#855b14", "#b8861e", "#eab308", "#facc15", "#fde68a", "#fefce8"),
    ),
    "crimson": _palette(
        "Crimson / Blood",
        ("#1f0710", "#4a0e22", "#7d1736", "#b91c48", "#e11d48", "#fb7185", "#fda4af", "#ffe4e6"),
    ),
}


def all_skin_palettes() -> dict[str, Palette]:
    """Return every selectable 1-click skin palette (curated skins + retro presets)."""
    combined: dict[str, Palette] = dict(SKIN_PRESETS)
    for key, palette in PALETTES.items():
        if key not in combined:
            combined[key] = palette
    return combined


def resolve_skin_palette(preset: Any) -> Palette:
    """Resolve and validate a named 1-click skin preset."""
    if not isinstance(preset, str) or not preset.strip():
        allowed = ", ".join(all_skin_palettes().keys())
        raise ProValidationError(f"skin preset must be one of: {allowed}.")
    normalized = preset.strip().lower().replace("-", "").replace("_", "").replace(" ", "")
    palettes = all_skin_palettes()
    alias_map = {
        key.replace("-", "").replace("_", ""): key for key in palettes
    }
    if normalized not in alias_map:
        allowed = ", ".join(palettes.keys())
        raise ProValidationError(f"Unsupported skin preset '{preset}'. Allowed: {allowed}.")
    return palettes[alias_map[normalized]]


def canonical_skin_preset_id(preset: str) -> str:
    """Return the canonical dictionary key for a validated skin preset name."""
    normalized = preset.strip().lower().replace("-", "").replace("_", "").replace(" ", "")
    palettes = all_skin_palettes()
    for key in palettes:
        if key.replace("-", "").replace("_", "") == normalized:
            return key
    allowed = ", ".join(palettes.keys())
    raise ProValidationError(f"Unsupported skin preset '{preset}'. Allowed: {allowed}.")


def skin_preset_catalog() -> list[dict[str, Any]]:
    """Serializable preset catalog exposed by GET /api/pro/pixel-art/options."""
    return [
        {
            "id": key,
            "label": palette.name,
            "colors": list(palette.hex_colors),
        }
        for key, palette in all_skin_palettes().items()
    ]


@dataclass(frozen=True)
class NormalMapConfig:
    """Validated configuration for optional 2D tangent-space normal map generation."""

    enabled: bool = False
    strength: float = DEFAULT_NORMAL_STRENGTH
    bevel_weight: float = DEFAULT_NORMAL_BEVEL_WEIGHT
    invert_y: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise ProValidationError("normal_map.enabled must be a boolean.")
        if not isinstance(self.invert_y, bool):
            raise ProValidationError("normal_map.invert_y must be a boolean.")
        if isinstance(self.strength, bool) or not isinstance(self.strength, (int, float)):
            raise ProValidationError(
                f"normal_strength must be a number between {MIN_NORMAL_STRENGTH} and {MAX_NORMAL_STRENGTH}."
            )
        strength_val = float(self.strength)
        if not math.isfinite(strength_val) or not (MIN_NORMAL_STRENGTH <= strength_val <= MAX_NORMAL_STRENGTH):
            raise ProValidationError(
                f"normal_strength must be between {MIN_NORMAL_STRENGTH} and {MAX_NORMAL_STRENGTH}."
            )
        object.__setattr__(self, "strength", strength_val)

        if isinstance(self.bevel_weight, bool) or not isinstance(self.bevel_weight, (int, float)):
            raise ProValidationError("normal_bevel_weight must be a number between 0.0 and 1.0.")
        bevel_val = float(self.bevel_weight)
        if not math.isfinite(bevel_val) or not (0.0 <= bevel_val <= 1.0):
            raise ProValidationError("normal_bevel_weight must be between 0.0 and 1.0.")
        object.__setattr__(self, "bevel_weight", bevel_val)


@dataclass(frozen=True)
class PaletteRecolorSpec:
    """Validated specification for indexed-palette skin recoloring (Skins 2D)."""

    preset: Optional[str] = None
    color_map: tuple[tuple[tuple[int, int, int], tuple[int, int, int]], ...] = ()
    preserve_outline: bool = True
    skin_name: Optional[str] = None

    def __post_init__(self) -> None:
        if not isinstance(self.preserve_outline, bool):
            raise ProValidationError("preserve_outline must be a boolean.")

        canonical_preset: Optional[str] = None
        if self.preset is not None:
            if not isinstance(self.preset, str):
                raise ProValidationError("preset must be a string or None.")
            stripped = self.preset.strip()
            if stripped:
                canonical_preset = canonical_skin_preset_id(stripped)
        object.__setattr__(self, "preset", canonical_preset)

        parsed_pairs: dict[tuple[int, int, int], tuple[int, int, int]] = {}
        raw_map = self.color_map
        if isinstance(raw_map, Mapping):
            for src, dst in raw_map.items():
                parsed_pairs[hex_to_rgb(src)] = hex_to_rgb(dst)
        elif isinstance(raw_map, (tuple, list)):
            for item in raw_map:
                if not isinstance(item, (tuple, list)) or len(item) != 2:
                    raise ProValidationError("color_map entries must be (source_color, target_color) pairs.")
                src_raw, dst_raw = item
                src_rgb = hex_to_rgb(src_raw) if isinstance(src_raw, str) else _validate_rgb_tuple(src_raw)
                dst_rgb = hex_to_rgb(dst_raw) if isinstance(dst_raw, str) else _validate_rgb_tuple(dst_raw)
                parsed_pairs[src_rgb] = dst_rgb
        elif raw_map is not None:
            raise ProValidationError("color_map must be a dict of '#rrggbb': '#rrggbb' pairs.")

        normalized_pairs = tuple(parsed_pairs.items())
        object.__setattr__(self, "color_map", normalized_pairs)

        if canonical_preset is None and not normalized_pairs:
            raise ProValidationError(
                "Recolor requires either a skin preset or a non-empty color_map."
            )

        if self.skin_name is not None:
            if isinstance(self.skin_name, str) and not self.skin_name.strip():
                object.__setattr__(self, "skin_name", None)
            else:
                object.__setattr__(self, "skin_name", validate_skin_slug(self.skin_name))

    @property
    def resolved_preset_palette(self) -> Optional[Palette]:
        if self.preset is None:
            return None
        return resolve_skin_palette(self.preset)

    @property
    def color_map_dict(self) -> dict[tuple[int, int, int], tuple[int, int, int]]:
        return dict(self.color_map)


def _validate_rgb_tuple(value: Any) -> tuple[int, int, int]:
    if (
        not isinstance(value, (tuple, list))
        or len(value) != 3
        or any(isinstance(c, bool) or not isinstance(c, int) or not (0 <= c <= 255) for c in value)
    ):
        raise ProValidationError(f"Invalid RGB color: {value!r}")
    return (int(value[0]), int(value[1]), int(value[2]))


__all__ = [
    "DEFAULT_NORMAL_BEVEL_WEIGHT",
    "DEFAULT_NORMAL_STRENGTH",
    "MAX_NORMAL_STRENGTH",
    "MIN_NORMAL_STRENGTH",
    "SKIN_PRESETS",
    "NormalMapConfig",
    "PaletteRecolorSpec",
    "all_skin_palettes",
    "canonical_skin_preset_id",
    "hex_to_rgb",
    "normalize_hex_color",
    "resolve_skin_palette",
    "rgb_to_hex",
    "skin_preset_catalog",
    "validate_skin_slug",
]
