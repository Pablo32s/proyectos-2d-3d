"""Domain ports for the B2 Phase 1 modular humanoid pipeline."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from pro_studio.domain.humanoid import HumanoidMetrics, HumanoidSpec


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


__all__ = ["HumanoidGeneratorPort", "HumanoidRepositoryPort"]
