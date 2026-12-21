"""Isolated FastAPI router for B2 Phase 1 modular humanoids (/api/pro/humanoid/*)."""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException

from pro_studio.api.humanoid_schemas import (
    HumanoidGenerateRequest,
    HumanoidGenerateResponse,
    HumanoidOptionsResponse,
)
from pro_studio.application.humanoid_dtos import GenerateHumanoidCommand
from pro_studio.application.use_cases.generate_humanoid import GenerateHumanoidUseCase
from pro_studio.domain.errors import (
    ProBlenderError,
    ProDomainError,
    ProEngineUnavailableError,
    ProValidationError,
)
from pro_studio.domain.humanoid import (
    HumanoidMorphology,
    HumanoidRigType,
    HumanoidSpec,
    HumanoidTargetEngine,
)


def create_humanoid_router(
    *,
    humanoid_uc: GenerateHumanoidUseCase,
    logger: Optional[logging.Logger] = None,
) -> APIRouter:
    """Build the isolated ``/api/pro/humanoid`` router (zero bpy/torch/hy3dgen imports)."""
    router = APIRouter(prefix="/api/pro/humanoid", tags=["pro-humanoid"])
    log = logger or logging.getLogger("pro_studio.humanoid.api")

    @router.get("/options", response_model=HumanoidOptionsResponse)
    def humanoid_options():
        return humanoid_uc.get_options().to_dict()

    @router.post("/generate", response_model=HumanoidGenerateResponse)
    async def generate_humanoid(req: HumanoidGenerateRequest):
        try:
            spec = HumanoidSpec(
                morphology=HumanoidMorphology(
                    gender=req.gender,
                    age=req.age,
                    muscle=req.muscle,
                    weight=req.weight,
                    proportions=req.proportions,
                    height_m=req.height_m,
                ),
                rig_type=HumanoidRigType.parse(req.rig_type),
                target_engine=HumanoidTargetEngine.parse(req.target_engine),
                export_fbx=bool(req.export_fbx),
            )
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        cmd = GenerateHumanoidCommand(spec=spec)
        log.info(
            "humanoid generate request rig=%s engine=%s height_m=%s fbx=%s",
            spec.rig_type.value,
            spec.target_engine.value,
            spec.morphology.height_m,
            spec.export_fbx,
        )
        try:
            dto = await asyncio.to_thread(humanoid_uc.execute, cmd)
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ProEngineUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except (ProBlenderError, ProDomainError) as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except Exception:
            log.exception("humanoid generation failed")
            raise HTTPException(
                status_code=500,
                detail="Humanoid generation failed. Check the Pro log for details.",
            )

        log.info(
            "humanoid completed %s (rig=%s, verts=%s, tris=%s, bones=%s, height_m=%s, %ss)",
            dto.asset_id,
            dto.rig_type,
            dto.verts,
            dto.tris,
            dto.bones,
            dto.height_m,
            dto.seconds,
        )
        return dto.to_dict()

    return router


__all__ = ["create_humanoid_router"]
