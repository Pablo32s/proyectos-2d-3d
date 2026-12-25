"""Pro HTTP routes: prompt builder, game_creature pipeline, game_humanoid placeholder, presets, health."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Callable, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from pro_studio.api.humanoid_routes import execute_humanoid_request
from pro_studio.api.humanoid_schemas import HumanoidGenerateRequest, HumanoidGenerateResponse
from pro_studio.application.dtos import (
    GameCreatureCommand,
    GeneratePromptCommand,
    GenerateTurnaroundCommand,
)
from pro_studio.application.use_cases.generate_game_creature import GameCreatureUseCase
from pro_studio.application.use_cases.generate_humanoid import GenerateHumanoidUseCase
from pro_studio.application.use_cases.generate_prompt import (
    GeneratePromptUseCase,
    GenerateTurnaroundSheetUseCase,
)
from pro_studio.api.schemas import (
    GameCreatureResponse,
    PresetsResponse,
    ProHealthResponse,
    ProProgressResponse,
    PromptRequest,
    PromptResponse,
    TurnaroundRequest,
    TurnaroundResponse,
)
from pro_studio.domain.errors import (
    HumanoidPipelineNotAvailableError,
    ProBlenderError,
    ProDomainError,
    ProEngineUnavailableError,
    ProPromptProviderError,
    ProValidationError,
)
from pro_studio.domain.game_creature import (
    GameCreatureConfig,
    PbrBakeConfig,
    RoughnessStyle,
    TextureSource,
)
from pro_studio.domain.game_presets import EntityType, ExportSettings, TargetEngine
from pro_studio.domain.game_presets import preset_for
from studio.domain.errors import ValidationError as FreeValidationError
from studio.domain.value_objects import ALLOWED_RESOLUTIONS, OctreeResolution
from studio.infrastructure.vision.image_loader import decode_image_bytes

DEFAULT_RESOLUTION = 448


def _decode_upload(raw: bytes):
    try:
        return decode_image_bytes(raw)
    except FreeValidationError as exc:
        raise ProValidationError(str(exc)) from exc


async def _parse_extra_views(
    file_left: Optional[UploadFile],
    file_right: Optional[UploadFile],
    file_back: Optional[UploadFile],
) -> dict[str, Any]:
    extra_images: dict[str, Any] = {}
    for slot, upload in (("left", file_left), ("right", file_right), ("back", file_back)):
        if upload is None:
            continue
        raw = await upload.read()
        if raw:
            extra_images[slot] = _decode_upload(raw)
    return extra_images


def create_pro_router(
    *,
    prompt_uc: GeneratePromptUseCase,
    turnaround_uc: GenerateTurnaroundSheetUseCase,
    creature_uc: GameCreatureUseCase,
    progress: Any,
    logger: logging.Logger,
    status_provider: Callable[[], dict[str, Any]],
    humanoid_uc: Optional[GenerateHumanoidUseCase] = None,
) -> APIRouter:
    """Build the isolated `/api/pro/*` router (namespaced away from Free's `/api/*`)."""
    router = APIRouter(prefix="/api/pro", tags=["pro"])

    @router.get("/health", response_model=ProHealthResponse)
    def pro_health():
        return status_provider()

    @router.get("/progress", response_model=ProProgressResponse)
    def pro_progress():
        return progress.snapshot()

    @router.get("/presets", response_model=PresetsResponse)
    def pro_presets():
        return {
            "entity_types": [
                {
                    "entity_type": entity.value,
                    "pose": entity.pose_clause,
                    "min_quads": preset_for(entity).min_quads,
                    "max_quads": preset_for(entity).max_quads,
                    "default_quads": preset_for(entity).default_quads,
                    "max_triangles": preset_for(entity).max_triangles,
                    "default_height_m": preset_for(entity).default_height_m,
                }
                for entity in EntityType
            ],
            "target_engines": [engine.value for engine in TargetEngine],
            "default_target_engine": TargetEngine.UNIVERSAL_GLB.value,
            "fbx_target_engines": [
                engine.value for engine in TargetEngine if engine.supports_optional_fbx
            ],
            "roughness_styles": {
                style.value: style.roughness for style in RoughnessStyle
            },
            "texture_sources": [source.value for source in TextureSource],
            "allowed_resolutions": sorted(ALLOWED_RESOLUTIONS),
            "default_resolution": DEFAULT_RESOLUTION,
        }

    @router.post("/generate-prompt", response_model=PromptResponse)
    def generate_prompt(req: PromptRequest):
        cmd = GeneratePromptCommand(
            entity_type=req.entity_type,
            description=req.description,
            style=req.style,
            enhance=bool(req.enhance),
        )
        try:
            return prompt_uc.execute(cmd).to_dict()
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ProPromptProviderError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.post("/generate-turnaround", response_model=TurnaroundResponse)
    def generate_turnaround(req: TurnaroundRequest):
        cmd = GenerateTurnaroundCommand(
            entity_type=req.entity_type, description=req.description, style=req.style
        )
        try:
            return turnaround_uc.execute(cmd).to_dict()
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ProPromptProviderError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ProDomainError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @router.post("/game-creature", response_model=GameCreatureResponse)
    async def game_creature(
        file: UploadFile = File(...),
        file_left: Optional[UploadFile] = File(None),
        file_right: Optional[UploadFile] = File(None),
        file_back: Optional[UploadFile] = File(None),
        entity_type: str = Form("creature"),
        target_engine: str = Form("universal_glb"),
        target_quads: Optional[int] = Form(None),
        height_m: float = Form(1.0),
        roughness_style: str = Form("stylized"),
        texture_source: str = Form("blender_4view"),
        export_fbx: bool = Form(False),
        resolution: int = Form(DEFAULT_RESOLUTION),
        steps: int = Form(30),
        guidance_scale: float = Form(5.5),
        seed: int = Form(1234),
        turnaround_sheet: bool = Form(True),
        swap_left_right: bool = Form(False),
        remove_bg: bool = Form(True),
    ):
        try:
            parsed_engine = TargetEngine.parse(target_engine)
            config = GameCreatureConfig(
                entity_type=EntityType.parse(entity_type),
                export=ExportSettings(target_engine=parsed_engine, export_fbx=bool(export_fbx)),
                target_quads=target_quads,
                height_m=float(height_m),
                roughness_style=RoughnessStyle.parse(roughness_style),
                texture_source=TextureSource.parse(texture_source),
                resolution=OctreeResolution(int(resolution)),
                steps=int(steps),
                guidance_scale=float(guidance_scale),
                seed=int(seed),
                pbr=PbrBakeConfig(),
            )
            primary_image = _decode_upload(await file.read())
            extra_images = await _parse_extra_views(file_left, file_right, file_back)
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        cmd = GameCreatureCommand(
            primary_image=primary_image,
            config=config,
            extra_images=extra_images,
            turnaround_sheet=bool(turnaround_sheet),
            swap_left_right=bool(swap_left_right),
            remove_bg=bool(remove_bg),
            source_filename=file.filename or "upload",
        )
        logger.info(
            "game_creature request source=%s entity=%s engine=%s texture=%s quads=%s height_m=%s fbx=%s",
            cmd.source_filename, config.entity_type.value, config.target_engine.value,
            config.texture_source.value, config.target_quads, config.height_m, config.export_fbx,
        )
        try:
            dto = await asyncio.to_thread(creature_uc.execute, cmd)
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (ProEngineUnavailableError, ProPromptProviderError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ProBlenderError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except ProDomainError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except Exception:
            logger.exception("game_creature generation failed for %s", cmd.source_filename)
            raise HTTPException(
                status_code=500,
                detail="game_creature generation failed. Check the Pro log for details.",
            )
        logger.info(
            "game_creature completed %s (entity=%s, quads=%s, tris~%s, %ss)",
            dto.filename, dto.entity_type, dto.quad_count, dto.triangle_equivalent, dto.seconds,
        )
        return dto.to_dict()

    @router.post("/game-humanoid", response_model=HumanoidGenerateResponse)
    async def game_humanoid(req: Optional[HumanoidGenerateRequest] = None):
        if humanoid_uc is None:
            raise HTTPException(
                status_code=501,
                detail=str(
                    HumanoidPipelineNotAvailableError(
                        "game_humanoid requires GenerateHumanoidUseCase (Phase B2 MPFB2)."
                    )
                ),
            )
        if req is None:
            raise HTTPException(status_code=422, detail="Humanoid JSON payload is required.")
        return await execute_humanoid_request(req, humanoid_uc=humanoid_uc, log=logger)

    return router
