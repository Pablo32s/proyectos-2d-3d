"""Isolated FastAPI router for B3 AI auto-rigging of `game_creature` meshes."""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from pro_studio.api.auto_rig_schemas import (
    AutoRigOptionsResponse,
    AutoRigResponse,
)
from pro_studio.application.auto_rig_dtos import AutoRigCommand
from pro_studio.application.use_cases.auto_rig_creature import (
    AutoRigCreatureUseCase,
)
from pro_studio.domain.auto_rig import (
    DEFAULT_UNIRIG_SEED,
    DEFAULT_UNIRIG_TIMEOUT_S,
    MAX_AUTO_RIG_UPLOAD_BYTES,
)
from pro_studio.domain.errors import (
    ProDomainError,
    ProEngineUnavailableError,
    ProValidationError,
)
from pro_studio.domain.game_presets import TargetEngine


async def _read_bounded_upload(upload: UploadFile, max_bytes: int) -> bytes:
    """Read an uploaded mesh without buffering unbounded payloads into RAM."""
    chunks: list[bytes] = []
    total = 0
    chunk_size = 1024 * 1024
    while True:
        chunk = await upload.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            max_mb = max_bytes // (1024 * 1024)
            raise ProValidationError(f"Uploaded mesh exceeds the {max_mb} MB limit.")
        chunks.append(chunk)
    return b"".join(chunks)


def create_auto_rig_router(
    *,
    auto_rig_uc: AutoRigCreatureUseCase,
    logger: Optional[logging.Logger] = None,
) -> APIRouter:
    """Build the isolated ``/api/pro/auto-rig`` router (extension of `game_creature`)."""
    router = APIRouter(prefix="/api/pro", tags=["pro-auto-rig"])
    log = logger or logging.getLogger("pro_studio.auto_rig.api")

    @router.get("/auto-rig/options", response_model=AutoRigOptionsResponse)
    def auto_rig_options():
        return auto_rig_uc.options()

    @router.post("/auto-rig", response_model=AutoRigResponse)
    async def auto_rig_creature(
        mesh: UploadFile = File(...),
        target_engine: str = Form(TargetEngine.UNIVERSAL_GLB.value),
        seed: int = Form(DEFAULT_UNIRIG_SEED),
        keep_intermediates: bool = Form(False),
        timeout_seconds: int = Form(DEFAULT_UNIRIG_TIMEOUT_S),
    ):
        try:
            raw_bytes = await _read_bounded_upload(mesh, MAX_AUTO_RIG_UPLOAD_BYTES)
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        cmd = AutoRigCommand(
            input_bytes=raw_bytes,
            source_filename=mesh.filename or "",
            target_engine=target_engine,
            seed=seed,
            keep_intermediates=bool(keep_intermediates),
            timeout_seconds=timeout_seconds,
        )
        log.info(
            "auto_rig request source=%s bytes=%d engine=%s seed=%d keep_intermediates=%s",
            cmd.source_filename,
            len(raw_bytes),
            cmd.target_engine,
            cmd.seed,
            cmd.keep_intermediates,
        )
        try:
            result = await asyncio.to_thread(auto_rig_uc.execute, cmd)
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ProEngineUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ProDomainError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except Exception:
            log.exception("auto_rig processing failed for %s", cmd.source_filename)
            raise HTTPException(
                status_code=500,
                detail="Auto-rigging failed. Check the Pro log for details.",
            )

        log.info(
            "auto_rig completed %s joints=%d skins=%d engine=%s backend=%s",
            result.job_id,
            result.joint_count,
            result.skin_count,
            result.target_engine,
            result.backend_used,
        )
        return result.to_dict()

    return router


__all__ = ["create_auto_rig_router"]
