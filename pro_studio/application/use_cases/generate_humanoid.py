"""Use case for B2 Phase 1 modular humanoid generation (MPFB2 via Blender subprocess)."""

from __future__ import annotations

import shutil
import time

from pro_studio.application.humanoid_dtos import (
    GenerateHumanoidCommand,
    HumanoidOptionsDTO,
    HumanoidResponseDTO,
)
from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.humanoid import (
    HEIGHT_MAX_M,
    HEIGHT_MIN_M,
    MORPH_MAX,
    MORPH_MIN,
    HumanoidMorphology,
    HumanoidRigType,
    HumanoidSpec,
    HumanoidTargetEngine,
)
from pro_studio.domain.humanoid_ports import HumanoidGeneratorPort, HumanoidRepositoryPort


class GenerateHumanoidUseCase:
    """Orchestrates humanoid generation via injected generator and repository ports."""

    def __init__(
        self,
        *,
        generator: HumanoidGeneratorPort,
        repository: HumanoidRepositoryPort,
    ) -> None:
        self._generator = generator
        self._repository = repository

    def get_options(self) -> HumanoidOptionsDTO:
        status = self._generator.availability()
        default_morph = HumanoidMorphology()
        return HumanoidOptionsDTO(
            blender_available=bool(status.get("blender_available", False)),
            mpfb2_available=bool(status.get("mpfb2_available", False)),
            reason=status.get("reason"),
            rigs=tuple({"value": rig.value, "label": rig.label} for rig in HumanoidRigType),
            engines=tuple(engine.value for engine in HumanoidTargetEngine),
            morphology={
                "gender": {"min": MORPH_MIN, "max": MORPH_MAX, "default": default_morph.gender},
                "age": {"min": MORPH_MIN, "max": MORPH_MAX, "default": default_morph.age},
                "muscle": {"min": MORPH_MIN, "max": MORPH_MAX, "default": default_morph.muscle},
                "weight": {"min": MORPH_MIN, "max": MORPH_MAX, "default": default_morph.weight},
                "proportions": {
                    "min": MORPH_MIN,
                    "max": MORPH_MAX,
                    "default": default_morph.proportions,
                },
                "height_m": {
                    "min": HEIGHT_MIN_M,
                    "max": HEIGHT_MAX_M,
                    "default": default_morph.height_m,
                },
            },
            defaults={
                "rig_type": HumanoidRigType.GAME_ENGINE.value,
                "target_engine": HumanoidTargetEngine.UNIVERSAL_GLB.value,
                "export_fbx": False,
            },
        )

    def execute(self, cmd: GenerateHumanoidCommand) -> HumanoidResponseDTO:
        if not isinstance(cmd, GenerateHumanoidCommand) or not isinstance(cmd.spec, HumanoidSpec):
            raise ProValidationError("GenerateHumanoidCommand with a valid HumanoidSpec is required.")

        started = time.perf_counter()
        asset_id = self._repository.allocate_asset_id()
        out_dir = self._repository.prepare_asset_dir(asset_id)
        try:
            metrics = self._generator.generate(cmd.spec, out_dir)
        except Exception:
            shutil.rmtree(out_dir, ignore_errors=True)
            raise

        glb_url = self._repository.public_url(asset_id, "humanoid.glb")
        fbx_url = (
            self._repository.public_url(asset_id, "humanoid.fbx")
            if "humanoid.fbx" in metrics.files
            else None
        )
        elapsed = round(max(0.0, time.perf_counter() - started), 2)
        return HumanoidResponseDTO(
            asset_id=asset_id,
            rig_type=metrics.rig_type,
            target_engine=cmd.spec.target_engine.value,
            verts=metrics.verts,
            tris=metrics.tris,
            bones=metrics.bones,
            height_m=metrics.height_m,
            files=metrics.files,
            glb_url=glb_url,
            fbx_url=fbx_url,
            seconds=elapsed,
            warnings=metrics.warnings,
        )


__all__ = ["GenerateHumanoidUseCase"]
