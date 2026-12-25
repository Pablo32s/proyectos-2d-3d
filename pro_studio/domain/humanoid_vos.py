"""Pure domain value objects for B2 Phase 2 modular wardrobe, team colors, and bone sockets.

Strictly CPU/stdlib only: zero imports of bpy, torch, hy3dgen, or trimesh.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Mapping

from pro_studio.domain.errors import ProValidationError

DEFAULT_OUTFIT_PRESET = "none"
DEFAULT_HAIR_PRESET = "none"
DEFAULT_PRIMARY_HEX = "#2563EB"
DEFAULT_SECONDARY_HEX = "#F8FAFC"
DEFAULT_ACCENT_HEX = "#F59E0B"

ALLOWED_ACCESSORY_EXTENSIONS: frozenset[str] = frozenset({".glb", ".gltf", ".obj", ".fbx"})
_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_PRESET_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def validate_hex_color(name: str, value: Any) -> str:
    """Validate and normalize a strict ``#RRGGBB`` hex color string."""
    if not isinstance(value, str):
        raise ProValidationError(f"{name} must be a hex color string like '#2563EB'.")
    cleaned = value.strip()
    if not _HEX_COLOR_RE.match(cleaned):
        raise ProValidationError(f"{name} must be a valid #RRGGBB hex color (got {value!r}).")
    return cleaned.upper()


def validate_preset_slug(name: str, value: Any) -> str:
    """Validate a safe preset slug (lowercase alphanumeric, hyphen, underscore)."""
    if not isinstance(value, str):
        raise ProValidationError(f"{name} must be a string.")
    cleaned = value.strip().lower()
    if not cleaned or not _PRESET_SLUG_RE.match(cleaned):
        raise ProValidationError(
            f"{name} must contain only lowercase letters, digits, '-' or '_' (got {value!r})."
        )
    return cleaned


def hex_to_rgb_tuple(hex_color: str) -> tuple[int, int, int]:
    """Convert a validated ``#RRGGBB`` hex string to an ``(r, g, b)`` 0..255 tuple."""
    normalized = validate_hex_color("hex_color", hex_color)
    return (
        int(normalized[1:3], 16),
        int(normalized[3:5], 16),
        int(normalized[5:7], 16),
    )


class HumanoidSocket(str, Enum):
    """Supported skeletal attachment sockets for Phase 2 accessories."""

    HEAD = "head"
    SPINE_03 = "spine_03"
    HAND_R = "hand_r"

    @classmethod
    def parse(cls, value: Any) -> "HumanoidSocket":
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise ProValidationError("socket name must be a string.")
        normalized = value.strip().lower()
        try:
            return cls(normalized)
        except ValueError as exc:
            allowed = [item.value for item in cls]
            raise ProValidationError(f"socket must be one of {allowed} (got {value!r}).") from exc


@dataclass(frozen=True)
class TeamColorPalette:
    """RGB Color ID team palette and baking mode for modular wardrobe pieces."""

    primary_hex: str = DEFAULT_PRIMARY_HEX
    secondary_hex: str = DEFAULT_SECONDARY_HEX
    accent_hex: str = DEFAULT_ACCENT_HEX
    bake_team_colors: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "primary_hex", validate_hex_color("primary_hex", self.primary_hex)
        )
        object.__setattr__(
            self, "secondary_hex", validate_hex_color("secondary_hex", self.secondary_hex)
        )
        object.__setattr__(
            self, "accent_hex", validate_hex_color("accent_hex", self.accent_hex)
        )
        if not isinstance(self.bake_team_colors, bool):
            raise ProValidationError("bake_team_colors must be a boolean.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "primary_hex": self.primary_hex,
            "secondary_hex": self.secondary_hex,
            "accent_hex": self.accent_hex,
            "bake_team_colors": self.bake_team_colors,
        }


@dataclass(frozen=True)
class SocketAccessoryBinding:
    """Immutable binding between a skeletal socket and an accessory mesh file."""

    socket: HumanoidSocket
    asset_path: Path

    def __post_init__(self) -> None:
        parsed_socket = HumanoidSocket.parse(self.socket)
        object.__setattr__(self, "socket", parsed_socket)
        if isinstance(self.asset_path, str):
            raw_str = self.asset_path.strip()
            if not raw_str:
                raise ProValidationError(f"Accessory path for socket '{parsed_socket.value}' is empty.")
            parsed_path = Path(raw_str)
        elif isinstance(self.asset_path, Path):
            parsed_path = self.asset_path
        else:
            raise ProValidationError(
                f"Accessory path for socket '{parsed_socket.value}' must be a Path or string."
            )
        if not str(parsed_path).strip():
            raise ProValidationError(f"Accessory path for socket '{parsed_socket.value}' is empty.")
        suffix = parsed_path.suffix.lower()
        if suffix not in ALLOWED_ACCESSORY_EXTENSIONS:
            allowed = sorted(ALLOWED_ACCESSORY_EXTENSIONS)
            raise ProValidationError(
                f"Accessory for socket '{parsed_socket.value}' must use one of {allowed} (got {suffix!r})."
            )
        object.__setattr__(self, "asset_path", parsed_path)


def normalize_socket_bindings(
    raw: Mapping[str, Any] | Iterable[SocketAccessoryBinding] | None,
) -> tuple[SocketAccessoryBinding, ...]:
    """Normalize a dict or iterable of socket bindings into a deterministic immutable tuple."""
    if raw is None:
        return ()
    seen: dict[HumanoidSocket, SocketAccessoryBinding] = {}
    if isinstance(raw, Mapping):
        for sock_key, path_val in raw.items():
            if path_val is None or (isinstance(path_val, str) and not path_val.strip()):
                continue
            binding = SocketAccessoryBinding(
                socket=HumanoidSocket.parse(sock_key),
                asset_path=path_val,
            )
            seen[binding.socket] = binding
    else:
        for item in raw:
            if not isinstance(item, SocketAccessoryBinding):
                raise ProValidationError(
                    "socket_accessories entries must be SocketAccessoryBinding instances."
                )
            if item.socket in seen:
                raise ProValidationError(f"Duplicate accessory binding for socket '{item.socket.value}'.")
            seen[item.socket] = item
    order = {sock: idx for idx, sock in enumerate(HumanoidSocket)}
    return tuple(sorted(seen.values(), key=lambda b: order[b.socket]))


@dataclass(frozen=True)
class WardrobePresetInfo:
    """Read-only catalog descriptor for an outfit or hair pack under ``assets/wardrobe/``."""

    id: str
    kind: str
    label: str
    description: str
    pieces: tuple[str, ...] = ()
    has_loose_cloth: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", validate_preset_slug("preset.id", self.id))
        if self.kind not in ("outfit", "hair"):
            raise ProValidationError(f"WardrobePresetInfo.kind must be 'outfit' or 'hair' (got {self.kind!r}).")
        object.__setattr__(self, "pieces", tuple(str(p) for p in self.pieces))
        if not isinstance(self.has_loose_cloth, bool):
            raise ProValidationError("has_loose_cloth must be a boolean.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "description": self.description,
            "pieces": list(self.pieces),
            "has_loose_cloth": self.has_loose_cloth,
        }


@dataclass(frozen=True)
class AccessoryPresetInfo:
    """Read-only catalog descriptor for a built-in socket accessory."""

    id: str
    label: str
    default_socket: HumanoidSocket
    path: Path

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", validate_preset_slug("accessory.id", self.id))
        object.__setattr__(self, "default_socket", HumanoidSocket.parse(self.default_socket))
        object.__setattr__(self, "path", Path(self.path))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "default_socket": self.default_socket.value,
        }


__all__ = [
    "ALLOWED_ACCESSORY_EXTENSIONS",
    "AccessoryPresetInfo",
    "DEFAULT_ACCENT_HEX",
    "DEFAULT_HAIR_PRESET",
    "DEFAULT_OUTFIT_PRESET",
    "DEFAULT_PRIMARY_HEX",
    "DEFAULT_SECONDARY_HEX",
    "HumanoidSocket",
    "SocketAccessoryBinding",
    "TeamColorPalette",
    "WardrobePresetInfo",
    "hex_to_rgb_tuple",
    "normalize_socket_bindings",
    "validate_hex_color",
    "validate_preset_slug",
]
