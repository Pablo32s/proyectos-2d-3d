"""Domain ports for the B3 print-ready figurine pipeline.

Strictly CPU/stdlib only: zero imports of bpy, torch, hy3dgen, or trimesh.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from pro_studio.domain.figurine import FigurineMetrics, FigurinePrintConfig


class FigurineProcessorPort(Protocol):
    """Processes an uploaded .glb/.obj mesh into print-ready STL/GLB artifacts via Blender."""

    def availability(self) -> dict[str, Any]:
        """Return availability metadata (blender_available, reason)."""
        ...

    def process(
        self,
        input_mesh: Path,
        config: FigurinePrintConfig,
        out_dir: Path,
    ) -> FigurineMetrics:
        """Process ``input_mesh`` into ``figurine.stl`` (+ optional ``base.stl`` & ``figurine.glb``)."""
        ...


class FigurineRepositoryPort(Protocol):
    """UUID-safe persistence contract for print-ready figurine jobs."""

    def allocate_job_id(self) -> str:
        ...

    def prepare_job_dir(self, job_id: str) -> Path:
        ...

    def save_input_mesh(self, job_id: str, filename: str, raw_bytes: bytes) -> Path:
        ...

    def public_url(self, job_id: str, filename: str) -> str:
        ...


__all__ = [
    "FigurineProcessorPort",
    "FigurineRepositoryPort",
]
