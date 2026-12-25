"""Application DTOs for the B3 Print-Ready Figurine pipeline.

Zero imports of bpy, torch, hy3dgen, or trimesh.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from pro_studio.domain.figurine import (
    FigurineBaseMode,
    FigurinePoseMode,
    FigurineStyle,
    FigurineSubjectScope,
    FigurineViewMode,
    PrinterProfile,
)

MAX_FIGURINE_UPLOAD_BYTES: int = 150 * 1024 * 1024


@dataclass(frozen=True)
class BuildFigurinePromptCommand:
    """Inbound command for generating a deterministic 2D figurine reference prompt."""

    view_mode: str = FigurineViewMode.TURNAROUND_2X2.value
    style: str = FigurineStyle.RESIN_1_7.value
    subject_scope: str = FigurineSubjectScope.SINGLE_SUBJECT.value
    pose_mode: str = FigurinePoseMode.COMPACT_PRINT_FRIENDLY.value
    complete_cropped_lower: bool = True
    extra_notes: str = ""


@dataclass(frozen=True)
class BuildFigurinePromptResult:
    """Outbound DTO carrying the copy-ready 2D prompt and verification checklist."""

    prompt: str
    checklist: tuple[str, ...]
    view_mode: str
    style: str
    subject_scope: str
    pose_mode: str
    complete_cropped_lower: bool
    extra_notes: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "prompt": self.prompt,
            "checklist": list(self.checklist),
            "view_mode": self.view_mode,
            "style": self.style,
            "subject_scope": self.subject_scope,
            "pose_mode": self.pose_mode,
            "complete_cropped_lower": self.complete_cropped_lower,
            "extra_notes": self.extra_notes,
        }


@dataclass(frozen=True)
class PrepareFigurineCommand:
    """Inbound command for preparing an uploaded .glb/.obj mesh for SLA/FDM printing."""

    input_bytes: bytes
    source_filename: str
    printer_profile: str = PrinterProfile.SLA_RESIN.value
    target_height_mm: Optional[float] = None
    relief_strength: Optional[float] = None
    add_base: bool = True
    base_mode: str = FigurineBaseMode.MERGED.value
    base_diameter_mm: Optional[float] = None
    base_thickness_mm: Optional[float] = None
    export_3mf: bool = False


@dataclass(frozen=True)
class FigurineDimensionsDTO:
    """Axis-aligned bounding box dimensions of the processed figurine in millimeters."""

    x: float
    y: float
    z: float

    def to_dict(self) -> dict[str, float]:
        return {"x": self.x, "y": self.y, "z": self.z}


@dataclass(frozen=True)
class PrepareFigurineResult:
    """Outbound DTO carrying export download URLs and bmesh validation metrics."""

    job_id: str
    printer_profile: str
    target_height_mm: float
    relief_strength: float
    relief_applied: bool
    add_base: bool
    base_mode: str
    base_diameter_mm: Optional[float]
    base_thickness_mm: float
    export_3mf: bool
    is_manifold: bool
    non_manifold_edges: int
    verts: int
    tris: int
    dimensions_mm: FigurineDimensionsDTO
    volume_cm3: float
    files: tuple[str, ...]
    stl_url: str
    base_stl_url: Optional[str] = None
    glb_url: Optional[str] = None
    threemf_url: Optional[str] = None
    downloads: tuple[tuple[str, str], ...] = ()
    warnings: tuple[str, ...] = ()
    seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "printer_profile": self.printer_profile,
            "target_height_mm": self.target_height_mm,
            "relief_strength": self.relief_strength,
            "relief_applied": self.relief_applied,
            "add_base": self.add_base,
            "base_mode": self.base_mode,
            "base_diameter_mm": self.base_diameter_mm,
            "base_thickness_mm": self.base_thickness_mm,
            "export_3mf": self.export_3mf,
            "is_manifold": self.is_manifold,
            "non_manifold_edges": self.non_manifold_edges,
            "verts": self.verts,
            "tris": self.tris,
            "dimensions_mm": self.dimensions_mm.to_dict(),
            "volume_cm3": self.volume_cm3,
            "files": list(self.files),
            "stl_url": self.stl_url,
            "base_stl_url": self.base_stl_url,
            "glb_url": self.glb_url,
            "threemf_url": self.threemf_url,
            "downloads": dict(self.downloads),
            "warnings": list(self.warnings),
            "seconds": self.seconds,
        }


__all__ = [
    "BuildFigurinePromptCommand",
    "BuildFigurinePromptResult",
    "FigurineDimensionsDTO",
    "MAX_FIGURINE_UPLOAD_BYTES",
    "PrepareFigurineCommand",
    "PrepareFigurineResult",
]
