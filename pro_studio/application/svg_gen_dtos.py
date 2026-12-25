"""Application DTOs for the standalone Raster-to-SVG generator."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pro_studio.domain.svg_gen import SvgGenConfig, SvgGenResult


@dataclass(frozen=True)
class GenerateSvgCommand:
    """Input command passed to ``GenerateSvgUseCase``."""

    image_bytes: bytes
    config: SvgGenConfig
    source_filename: str = "icon"


def svg_gen_result_to_dict(result: SvgGenResult) -> dict[str, Any]:
    """Serialize an ``SvgGenResult`` value object into a JSON-ready payload."""
    return {
        "asset_id": result.asset_id,
        "filename": result.filename,
        "svg_url": result.svg_url,
        "svg_content": result.svg_content,
        "viewbox": result.viewbox,
        "path_count": result.path_count,
        "byte_size": result.byte_size,
        "mode": result.mode.value,
        "detected_colors": list(result.detected_colors),
        "backend_used": result.backend_used,
        "warning": result.warning,
    }


__all__ = ["GenerateSvgCommand", "svg_gen_result_to_dict"]
