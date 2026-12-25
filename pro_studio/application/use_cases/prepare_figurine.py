"""Use case for preparing uploaded .glb/.obj meshes into print-ready SLA/FDM figurines.

Zero imports of bpy, torch, hy3dgen, or trimesh.
"""

from __future__ import annotations

import time
import uuid
from pathlib import Path, PurePosixPath
from typing import Any, Optional

from pro_studio.application.figurine_dtos import (
    MAX_FIGURINE_UPLOAD_BYTES,
    FigurineDimensionsDTO,
    PrepareFigurineCommand,
    PrepareFigurineResult,
)
from pro_studio.domain.errors import (
    ProDomainError,
    ProEngineUnavailableError,
    ProValidationError,
)
from pro_studio.domain.figurine import (
    ALLOWED_FIGURINE_FILENAMES,
    ALLOWED_FIGURINE_INPUT_EXTENSIONS,
    BASE_DIAMETER_MAX_MM,
    BASE_DIAMETER_MIN_MM,
    BASE_THICKNESS_MAX_MM,
    BASE_THICKNESS_MIN_MM,
    EXTRA_NOTES_MAX_LEN,
    HEIGHT_MAX_MM,
    HEIGHT_MIN_MM,
    PRINTER_PROFILE_DEFAULTS,
    RELIEF_MAX,
    RELIEF_MIN,
    FigurineBaseMode,
    FigurinePrintConfig,
    PrinterProfile,
)
from pro_studio.domain.figurine_ports import (
    FigurineProcessorPort,
    FigurineRepositoryPort,
)

_PRINTER_PROFILE_LABELS: dict[PrinterProfile, str] = {
    PrinterProfile.SLA_RESIN: "Resin (SLA)",
    PrinterProfile.FDM_FILAMENT: "Filament (FDM)",
}

_BASE_MODE_LABELS: dict[FigurineBaseMode, str] = {
    FigurineBaseMode.MERGED: "Merged Plinth (Single STL)",
    FigurineBaseMode.SEPARATE: "Separate Base (figurine.stl + base.stl)",
}


def validate_figurine_upload_filename(raw_name: Optional[str]) -> str:
    """Validate an uploaded figurine mesh filename and return a safe ``input.<ext>`` name.

    Strips any client-supplied directory components and enforces ``.glb`` / ``.obj``.
    """
    if not isinstance(raw_name, str) or "\x00" in raw_name:
        raise ProValidationError("Uploaded figurine mesh must have a valid filename.")

    normalized = raw_name.replace("\\", "/").strip()
    leaf = PurePosixPath(normalized).name if normalized else ""
    if not leaf or leaf in (".", ".."):
        raise ProValidationError("Uploaded figurine mesh must have a valid filename.")

    suffix = PurePosixPath(leaf).suffix.lower()
    if suffix not in ALLOWED_FIGURINE_INPUT_EXTENSIONS:
        allowed = sorted(ALLOWED_FIGURINE_INPUT_EXTENSIONS)
        raise ProValidationError(
            f"Unsupported figurine mesh format '{suffix or 'none'}'. Allowed: {allowed}."
        )
    return f"input{suffix}"


def _validate_job_id(job_id: str) -> str:
    if (
        not isinstance(job_id, str)
        or not job_id
        or "/" in job_id
        or "\\" in job_id
        or ".." in job_id
        or "\x00" in job_id
    ):
        raise ProValidationError("Invalid figurine job ID.")
    try:
        return str(uuid.UUID(job_id))
    except ValueError as exc:
        raise ProValidationError("Figurine job ID must be a valid UUID.") from exc


def _validate_artifact_filename(filename: str) -> str:
    if (
        not isinstance(filename, str)
        or not filename
        or "/" in filename
        or "\\" in filename
        or ".." in filename
        or "\x00" in filename
        or filename not in ALLOWED_FIGURINE_FILENAMES
    ):
        raise ProValidationError("Invalid figurine artifact filename.")
    return filename


class PrepareFigurineUseCase:
    """Orchestrates upload validation, UUID-safe storage, and headless Blender figurine processing."""

    def __init__(
        self,
        *,
        processor: FigurineProcessorPort,
        repository: FigurineRepositoryPort,
        max_upload_bytes: int = MAX_FIGURINE_UPLOAD_BYTES,
    ) -> None:
        if not isinstance(max_upload_bytes, int) or isinstance(max_upload_bytes, bool) or max_upload_bytes <= 0:
            raise ProValidationError("max_upload_bytes must be a positive integer.")
        self._processor = processor
        self._repository = repository
        self._max_upload_bytes = max_upload_bytes

    @property
    def max_upload_bytes(self) -> int:
        return self._max_upload_bytes

    def options(self) -> dict[str, Any]:
        """Expose live Blender availability, SLA/FDM defaults, and validation constraints."""
        status = self._processor.availability()
        default_cfg = FigurinePrintConfig()
        return {
            "blender_available": bool(status.get("blender_available", False)),
            "reason": status.get("reason"),
            "printer_profiles": [
                {
                    "value": profile.value,
                    "label": _PRINTER_PROFILE_LABELS[profile],
                    "defaults": {
                        "target_height_mm": PRINTER_PROFILE_DEFAULTS[profile].target_height_mm,
                        "relief_strength": PRINTER_PROFILE_DEFAULTS[profile].relief_strength,
                        "base_thickness_mm": PRINTER_PROFILE_DEFAULTS[profile].base_thickness_mm,
                        "voxel_size_min_mm": PRINTER_PROFILE_DEFAULTS[profile].voxel_size_min_mm,
                        "voxel_size_max_mm": PRINTER_PROFILE_DEFAULTS[profile].voxel_size_max_mm,
                        "smooth_factor": PRINTER_PROFILE_DEFAULTS[profile].smooth_factor,
                        "smooth_iterations": PRINTER_PROFILE_DEFAULTS[profile].smooth_iterations,
                        "max_tris": PRINTER_PROFILE_DEFAULTS[profile].max_tris,
                        "bottom_chamfer_mm": PRINTER_PROFILE_DEFAULTS[profile].bottom_chamfer_mm,
                    },
                }
                for profile in PrinterProfile
            ],
            "base_modes": [
                {"value": mode.value, "label": _BASE_MODE_LABELS[mode]}
                for mode in FigurineBaseMode
            ],
            "defaults": {
                "printer_profile": default_cfg.printer_profile.value,
                "target_height_mm": default_cfg.target_height_mm,
                "relief_strength": default_cfg.relief_strength,
                "add_base": default_cfg.add_base,
                "base_mode": default_cfg.base_mode.value,
                "base_diameter_mm": default_cfg.base_diameter_mm,
                "base_thickness_mm": default_cfg.base_thickness_mm,
                "export_3mf": default_cfg.export_3mf,
            },
            "constraints": {
                "target_height_mm": {"min": HEIGHT_MIN_MM, "max": HEIGHT_MAX_MM},
                "relief_strength": {"min": RELIEF_MIN, "max": RELIEF_MAX},
                "base_diameter_mm": {"min": BASE_DIAMETER_MIN_MM, "max": BASE_DIAMETER_MAX_MM},
                "base_thickness_mm": {"min": BASE_THICKNESS_MIN_MM, "max": BASE_THICKNESS_MAX_MM},
                "extra_notes_max_len": EXTRA_NOTES_MAX_LEN,
                "max_upload_bytes": self._max_upload_bytes,
            },
            "supported_extensions": sorted(ALLOWED_FIGURINE_INPUT_EXTENSIONS),
        }

    def execute(self, cmd: PrepareFigurineCommand) -> PrepareFigurineResult:
        """Validate upload and settings, persist input mesh, run Blender processor, and return DTO."""
        if not isinstance(cmd.input_bytes, (bytes, bytearray)) or len(cmd.input_bytes) == 0:
            raise ProValidationError("Uploaded figurine mesh file is empty.")
        if len(cmd.input_bytes) > self._max_upload_bytes:
            max_mb = max(1, self._max_upload_bytes // (1024 * 1024))
            raise ProValidationError(
                f"Uploaded figurine mesh exceeds the {max_mb} MB limit."
            )

        safe_input_name = validate_figurine_upload_filename(cmd.source_filename)
        config = FigurinePrintConfig(
            printer_profile=cmd.printer_profile,
            target_height_mm=cmd.target_height_mm,
            relief_strength=cmd.relief_strength,
            add_base=cmd.add_base,
            base_mode=cmd.base_mode,
            base_diameter_mm=cmd.base_diameter_mm,
            base_thickness_mm=cmd.base_thickness_mm,
            export_3mf=cmd.export_3mf,
        )

        status = self._processor.availability()
        if not status.get("blender_available", False):
            raise ProEngineUnavailableError(
                status.get("reason") or "Blender is unavailable for figurine processing."
            )

        started = time.monotonic()
        job_id = self._repository.allocate_job_id()
        job_dir = self._repository.prepare_job_dir(job_id)
        input_path = self._repository.save_input_mesh(
            job_id, safe_input_name, bytes(cmd.input_bytes)
        )
        metrics = self._processor.process(input_path, config, job_dir)
        elapsed = round(max(0.0, time.monotonic() - started), 2)

        download_pairs = tuple(
            (filename, self._repository.public_url(job_id, filename))
            for filename in metrics.files
        )
        downloads = dict(download_pairs)

        return PrepareFigurineResult(
            job_id=job_id,
            printer_profile=config.printer_profile.value,
            target_height_mm=float(config.target_height_mm),
            relief_strength=float(config.relief_strength),
            relief_applied=metrics.relief_applied,
            add_base=config.add_base,
            base_mode=config.base_mode.value,
            base_diameter_mm=config.base_diameter_mm,
            base_thickness_mm=float(config.base_thickness_mm),
            export_3mf=config.export_3mf,
            is_manifold=metrics.is_manifold,
            non_manifold_edges=metrics.non_manifold_edges,
            verts=metrics.verts,
            tris=metrics.tris,
            dimensions_mm=FigurineDimensionsDTO(
                x=metrics.dimensions_mm.x,
                y=metrics.dimensions_mm.y,
                z=metrics.dimensions_mm.z,
            ),
            volume_cm3=metrics.volume_cm3,
            files=metrics.files,
            stl_url=downloads["figurine.stl"],
            base_stl_url=downloads.get("base.stl"),
            glb_url=downloads.get("figurine.glb"),
            threemf_url=downloads.get("figurine.3mf"),
            downloads=download_pairs,
            warnings=metrics.warnings,
            seconds=elapsed,
        )

    def resolve_artifact(self, job_id: str, filename: str) -> Path:
        """Resolve an exported figurine artifact safely after UUID and allowlist checks."""
        uid = _validate_job_id(job_id)
        safe_name = _validate_artifact_filename(filename)

        resolver = getattr(self._repository, "resolve_artifact_path", None)
        if not callable(resolver):
            raise ProDomainError(
                "Figurine repository does not support secure artifact resolution."
            )

        target = Path(resolver(uid, safe_name)).resolve()
        if not target.is_file():
            raise FileNotFoundError(f"Figurine artifact '{safe_name}' not found for job '{uid}'.")
        return target


__all__ = [
    "PrepareFigurineUseCase",
    "validate_figurine_upload_filename",
]
