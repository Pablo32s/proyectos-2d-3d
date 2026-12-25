"""Isolated FastAPI router for the B3 Print-Ready Figurine pipeline: /api/pro/figurine/*.

Zero imports of bpy, torch, hy3dgen, or trimesh.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from pro_studio.api.figurine_schemas import (
    FigurineOptionsResponse,
    FigurinePrepareResponse,
    FigurinePromptRequest,
    FigurinePromptResponse,
)
from pro_studio.application.figurine_dtos import (
    BuildFigurinePromptCommand,
    PrepareFigurineCommand,
)
from pro_studio.application.use_cases.build_figurine_prompt import (
    BuildFigurinePromptUseCase,
)
from pro_studio.application.use_cases.prepare_figurine import (
    PrepareFigurineUseCase,
)
from pro_studio.domain.errors import (
    ProBlenderError,
    ProDomainError,
    ProEngineUnavailableError,
    ProValidationError,
)
from pro_studio.domain.figurine import FigurineBaseMode, PrinterProfile

_ARTIFACT_MEDIA_TYPES: dict[str, str] = {
    ".stl": "model/stl",
    ".glb": "model/gltf-binary",
    ".3mf": "model/3mf",
}


async def _read_bounded_upload(upload: UploadFile, max_bytes: int) -> bytes:
    """Stream an uploaded mesh with a hard byte ceiling to avoid unbounded RAM buffering."""
    chunks: list[bytes] = []
    total = 0
    chunk_size = 1024 * 1024
    while True:
        chunk = await upload.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            max_mb = max(1, max_bytes // (1024 * 1024))
            raise ProValidationError(
                f"Uploaded figurine mesh exceeds the {max_mb} MB limit."
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _parse_optional_float(name: str, raw: Optional[str]) -> Optional[float]:
    if raw is None:
        return None
    text = raw.strip()
    if not text or text.lower() in ("none", "null", "auto"):
        return None
    try:
        return float(text)
    except ValueError as exc:
        raise ProValidationError(f"{name} must be a valid number.") from exc


def create_figurine_router(
    *,
    prompt_uc: BuildFigurinePromptUseCase,
    prepare_uc: PrepareFigurineUseCase,
    logger: Optional[logging.Logger] = None,
) -> APIRouter:
    """Build the isolated ``/api/pro/figurine`` router (zero bpy/torch/hy3dgen/trimesh)."""
    router = APIRouter(prefix="/api/pro/figurine", tags=["pro-figurine"])
    log = logger or logging.getLogger("pro_studio.figurine.api")

    @router.get("/options", response_model=FigurineOptionsResponse)
    def figurine_options():
        payload = prepare_uc.options()
        payload["prompt"] = prompt_uc.options()
        return payload

    @router.post("/prompt", response_model=FigurinePromptResponse)
    def build_figurine_prompt(req: FigurinePromptRequest):
        cmd = BuildFigurinePromptCommand(
            view_mode=req.view_mode,
            style=req.style,
            subject_scope=req.subject_scope,
            pose_mode=req.pose_mode,
            complete_cropped_lower=bool(req.complete_cropped_lower),
            extra_notes=req.extra_notes,
        )
        try:
            return prompt_uc.execute(cmd).to_dict()
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ProDomainError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @router.post("/prepare", response_model=FigurinePrepareResponse)
    async def prepare_figurine(
        file: Optional[UploadFile] = File(None),
        mesh: Optional[UploadFile] = File(None),
        printer_profile: str = Form(PrinterProfile.SLA_RESIN.value),
        target_height_mm: Optional[str] = Form(None),
        relief_strength: Optional[str] = Form(None),
        add_base: bool = Form(True),
        base_mode: str = Form(FigurineBaseMode.MERGED.value),
        base_diameter_mm: Optional[str] = Form(None),
        base_thickness_mm: Optional[str] = Form(None),
        export_3mf: bool = Form(False),
    ):
        upload = file if file is not None else mesh
        if upload is None:
            raise HTTPException(
                status_code=400,
                detail="Uploaded figurine mesh file (.glb or .obj) is required.",
            )

        try:
            parsed_height = _parse_optional_float("target_height_mm", target_height_mm)
            parsed_relief = _parse_optional_float("relief_strength", relief_strength)
            parsed_diameter = _parse_optional_float("base_diameter_mm", base_diameter_mm)
            parsed_thickness = _parse_optional_float("base_thickness_mm", base_thickness_mm)
            raw_bytes = await _read_bounded_upload(upload, prepare_uc.max_upload_bytes)
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        cmd = PrepareFigurineCommand(
            input_bytes=raw_bytes,
            source_filename=upload.filename or "",
            printer_profile=printer_profile,
            target_height_mm=parsed_height,
            relief_strength=parsed_relief,
            add_base=bool(add_base),
            base_mode=base_mode,
            base_diameter_mm=parsed_diameter,
            base_thickness_mm=parsed_thickness,
            export_3mf=bool(export_3mf),
        )
        log.info(
            "figurine prepare request source=%s bytes=%d profile=%s height_mm=%s relief=%s add_base=%s base_mode=%s export_3mf=%s",
            cmd.source_filename,
            len(raw_bytes),
            cmd.printer_profile,
            cmd.target_height_mm,
            cmd.relief_strength,
            cmd.add_base,
            cmd.base_mode,
            cmd.export_3mf,
        )
        try:
            result = await asyncio.to_thread(prepare_uc.execute, cmd)
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ProEngineUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except (ProBlenderError, ProDomainError) as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except Exception:
            log.exception("figurine preparation failed for %s", cmd.source_filename)
            raise HTTPException(
                status_code=500,
                detail="Figurine preparation failed. Check the Pro log for details.",
            )

        log.info(
            "figurine completed %s profile=%s manifold=%s tris=%d vol_cm3=%.2f files=%s (%ss)",
            result.job_id,
            result.printer_profile,
            result.is_manifold,
            result.tris,
            result.volume_cm3,
            list(result.files),
            result.seconds,
        )
        return result.to_dict()

    @router.get("/files/{job_id}/{filename}")
    def download_figurine_artifact(job_id: str, filename: str):
        try:
            target = prepare_uc.resolve_artifact(job_id, filename)
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ProDomainError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

        media_type = _ARTIFACT_MEDIA_TYPES.get(
            target.suffix.lower(), "application/octet-stream"
        )
        return FileResponse(
            path=str(target),
            filename=target.name,
            media_type=media_type,
        )

    return router


__all__ = ["create_figurine_router"]
