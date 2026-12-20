"""Curated immutable color palettes for the 2D Pixel Art module (Bloque A, Fase 1)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


def _rgb(hex_value: str) -> tuple[int, int, int]:
    cleaned = hex_value.strip().lstrip("#")
    if len(cleaned) != 6:
        raise ValueError(f"Invalid palette hex color: {hex_value!r}")
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))


def _hex_to_rgb_tuple(hex_colors: Iterable[str]) -> tuple[tuple[int, int, int], ...]:
    return tuple(_rgb(value) for value in hex_colors)


@dataclass(frozen=True)
class Palette:
    """Immutable RGB palette preset."""

    name: str
    colors: tuple[tuple[int, int, int], ...]

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Palette.name must be a non-empty string.")
        if not self.colors:
            raise ValueError("Palette.colors must not be empty.")
        normalized = []
        for color in self.colors:
            if (
                not isinstance(color, tuple)
                or len(color) != 3
                or any(isinstance(channel, bool) or not isinstance(channel, int) for channel in color)
                or any(not (0 <= channel <= 255) for channel in color)
            ):
                raise ValueError(f"Invalid RGB color in palette '{self.name}': {color!r}")
            normalized.append(color)
        if len(set(normalized)) != len(normalized):
            raise ValueError(f"Palette '{self.name}' contains duplicate colors.")
        object.__setattr__(self, "colors", tuple(normalized))

    @property
    def size(self) -> int:
        return len(self.colors)

    @property
    def hex_colors(self) -> tuple[str, ...]:
        return tuple(f"#{r:02x}{g:02x}{b:02x}" for r, g, b in self.colors)


PICO8_PALETTE = Palette(
    name="PICO-8",
    colors=_hex_to_rgb_tuple(
        (
            "#000000", "#1d2b53", "#7e2553", "#008751",
            "#ab5236", "#5f574f", "#c2c3c7", "#fff1e8",
            "#ff004d", "#ffa300", "#ffec27", "#00e436",
            "#29adff", "#83769c", "#ff77a8", "#ffccaa",
        )
    ),
)

GAMEBOY_PALETTE = Palette(
    name="GameBoy",
    colors=_hex_to_rgb_tuple(("#0f380f", "#306230", "#8bac0f", "#9bbc0f")),
)

# Endesga 32: 28 warm/earthy ramps + 4 cool neutrals, 32 unique colors.
ENDESGA32_PALETTE = Palette(
    name="Endesga 32",
    colors=_hex_to_rgb_tuple(
        (
            "#be4a2f", "#d77643", "#ead4aa", "#e4a672",
            "#b86f50", "#733e39", "#3e2731", "#a22633",
            "#e43b44", "#f77622", "#feae34", "#fee761",
            "#63c74d", "#3e8948", "#265c42", "#193c3e",
            "#124e78", "#2e6f95", "#3dc3e8", "#7ad4e0",
            "#e8d8c6", "#b8b8b8", "#7c7c7c", "#4b4b4b",
            "#2b2b2b", "#1a1a1a", "#f5f5f5", "#ffffff",
            "#c0cbdc", "#8b9bb4", "#5a6988", "#3a4466",
        )
    ),
)

# Representative 32-color SNES-style palette (15-bit inspired, cohesive ramps).
SNES_PALETTE = Palette(
    name="SNES",
    colors=_hex_to_rgb_tuple(
        (
            "#000000", "#ffffff", "#7c7c7c", "#c0c0c0", "#5a5a5a",
            "#e40058", "#a40000", "#7a0000", "#ff6b6b",
            "#f8b800", "#ffcc00", "#e08000", "#a05000",
            "#98e800", "#58d854", "#00a800", "#007800", "#004800",
            "#38b8e8", "#0078f8", "#0040a0", "#1a2a6c", "#88d8ff",
            "#f8d8a8", "#e0a070", "#a86830", "#704018", "#402010",
            "#b060e0", "#8040c0", "#d8a0f0", "#ff9cc8",
        )
    ),
)

PALETTES: dict[str, Palette] = {
    "pico8": PICO8_PALETTE,
    "gameboy": GAMEBOY_PALETTE,
    "endesga32": ENDESGA32_PALETTE,
    "snes": SNES_PALETTE,
}

__all__ = [
    "Palette",
    "PALETTES",
    "PICO8_PALETTE",
    "GAMEBOY_PALETTE",
    "ENDESGA32_PALETTE",
    "SNES_PALETTE",
]
