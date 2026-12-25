"""Domain ports for the B2 modular humanoid pipeline (Phase 1 + Phase 2)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional, Protocol

from pro_studio.domain.humanoid import HumanoidMetrics, HumanoidSpec
from pro_studio.domain.humanoid_vos import AccessoryPresetInfo, WardrobePresetInfo


class HumanoidGeneratorPort(Protocol):
    """Generates a rigged parametric humanoid mesh inside an isolated Blender/MPFB2 worker."""

    def availability(self) -> dict[str, Any]:
        """Return availability metadata (blender_available, mpfb2_available, reason)."""
        ...

    def generate(self, spec: HumanoidSpec, out_dir: Path) -> HumanoidMetrics:
        """Generate humanoid.glb (and optional humanoid.fbx) inside ``out_dir``."""
        ...


class HumanoidRepositoryPort(Protocol):
    """UUID-safe persistence contract for generated humanoid assets."""

    def allocate_asset_id(self) -> str:
        ...

    def prepare_asset_dir(self, asset_id: str) -> Path:
        ...

    def public_url(self, asset_id: str, filename: str) -> str:
        ...


class HumanoidWardrobeCatalogPort(Protocol):
    """Discovers and safely resolves modular wardrobe, hair, and socket accessory assets."""

    def wardrobe_root(self) -> Path:
        ...

    def list_outfits(self) -> tuple[WardrobePresetInfo, ...]:
        ...

    def list_hairs(self) -> tuple[WardrobePresetInfo, ...]:
        ...

    def list_accessories(self) -> tuple[AccessoryPresetInfo, ...]:
        ...

    def resolve_outfit_dir(self, preset_id: str) -> Optional[Path]:
        ...

    def resolve_hair_dir(self, preset_id: str) -> Optional[Path]:
        ...

    def resolve_accessory_path(self, raw_ref: str) -> Path:
        ...


__all__ = [
    "HumanoidGeneratorPort",
    "HumanoidRepositoryPort",
    "HumanoidWardrobeCatalogPort",
]
