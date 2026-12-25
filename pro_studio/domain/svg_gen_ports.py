"""Ports (Protocol contracts) for the standalone Raster-to-SVG generator."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from pro_studio.domain.svg_gen import SvgGenConfig, SvgGenResult


@runtime_checkable
class SvgVectorizerPort(Protocol):
    """Vectorizes raster image bytes into an optimized SVG result."""

    def vectorize(self, image_bytes: bytes, config: SvgGenConfig) -> SvgGenResult:
        ...


@runtime_checkable
class SvgGenRepositoryPort(Protocol):
    """UUID-safe persistence under outputs/pro/svg-gen/<uuid>/<stem>.svg."""

    def allocate_asset_id(self) -> str:
        ...

    def save_svg(
        self,
        asset_id: str,
        stem: str,
        svg_content: str,
    ) -> Path:
        ...

    def public_url(self, asset_id: str, filename: str) -> str:
        ...
