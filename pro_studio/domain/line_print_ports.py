"""Ports (Protocol contracts) for the isolated Line-to-3D printable outline pipeline."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from pro_studio.domain.line_print import (
    LinePrintArtifacts,
    LinePrintPreviewResult,
    LinePrintSpec,
)


@runtime_checkable
class LineExtractorPort(Protocol):
    """Converts input image or SVG bytes into normalized 2D polylines/polygons."""

    def extract(
        self,
        raw_bytes: bytes,
        *,
        filename: str,
        spec: LinePrintSpec,
    ) -> dict[str, Any]:
        ...


@runtime_checkable
class ParametricExtruderPort(Protocol):
    """Builds 2D SVG previews and watertight mm-scaled STL meshes from 2D geometry."""

    def preview(
        self,
        geometry: Any,
        spec: LinePrintSpec,
    ) -> LinePrintPreviewResult:
        ...

    def export_stl(
        self,
        geometry: Any,
        spec: LinePrintSpec,
        output_stl_path: Path,
    ) -> tuple[LinePrintPreviewResult, bool, int]:
        ...


@runtime_checkable
class LinePrintRepositoryPort(Protocol):
    """UUID-safe persistence under outputs/pro/line-print/."""

    def allocate_asset_id(self) -> str:
        ...

    def asset_dir(self, asset_id: str) -> Path:
        ...

    def save_artifacts(
        self,
        asset_id: str,
        *,
        stl_path: Path,
        svg_content: str,
        metrics: LinePrintPreviewResult,
        is_watertight: bool,
        triangle_count: int,
    ) -> LinePrintArtifacts:
        ...

    def public_url(self, asset_id: str, filename: str) -> str:
        ...
