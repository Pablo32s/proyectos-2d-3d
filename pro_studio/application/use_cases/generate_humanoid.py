"""Use case for B2 modular humanoid generation (Phase 1 + Phase 2 MPFB2)."""

from __future__ import annotations

import shutil
import time
from typing import Mapping, Optional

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
from pro_studio.domain.humanoid_ports import (
    HumanoidGeneratorPort,
    HumanoidRepositoryPort,
    HumanoidWardrobeCatalogPort,
)
from pro_studio.domain.humanoid_vos import (
    DEFAULT_ACCENT_HEX,
    DEFAULT_HAIR_PRESET,
    DEFAULT_OUTFIT_PRESET,
    DEFAULT_PRIMARY_HEX,
    DEFAULT_SECONDARY_HEX,
    HumanoidSocket,
    SocketAccessoryBinding,
)
from pro_studio.infrastructure.wardrobe_catalog import FilesystemWardrobeCatalog


class GenerateHumanoidUseCase:
    """Orchestrates humanoid generation via injected generator, repository, and wardrobe catalog ports."""

    def __init__(
        self,
        *,
        generator: HumanoidGeneratorPort,
        repository: HumanoidRepositoryPort,
        wardrobe_catalog: Optional[HumanoidWardrobeCatalogPort] = None,
    ) -> None:
        self._generator = generator
        self._repository = repository
        self._catalog: HumanoidWardrobeCatalogPort = (
            wardrobe_catalog if wardrobe_catalog is not None else FilesystemWardrobeCatalog()
        )

    def resolve_socket_accessories(
        self, raw_sockets: Mapping[str, str] | None
    ) -> tuple[SocketAccessoryBinding, ...]:
        """Resolve HTTP socket accessory IDs or paths against the catalog's safe asset roots."""
        if not raw_sockets:
            return ()
        resolved: list[SocketAccessoryBinding] = []
        for sock_key, raw_ref in raw_sockets.items():
            if raw_ref is None or (isinstance(raw_ref, str) and not raw_ref.strip()):
                continue
            socket = HumanoidSocket.parse(sock_key)
            path = self._catalog.resolve_accessory_path(raw_ref)
            resolved.append(SocketAccessoryBinding(socket=socket, asset_path=path))
        return tuple(resolved)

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
                "outfit_preset": DEFAULT_OUTFIT_PRESET,
                "hair_preset": DEFAULT_HAIR_PRESET,
                "primary_hex": DEFAULT_PRIMARY_HEX,
                "secondary_hex": DEFAULT_SECONDARY_HEX,
                "accent_hex": DEFAULT_ACCENT_HEX,
                "bake_team_colors": False,
            },
            outfits=tuple(item.to_dict() for item in self._catalog.list_outfits()),
            hairs=tuple(item.to_dict() for item in self._catalog.list_hairs()),
            accessories=tuple(item.to_dict() for item in self._catalog.list_accessories()),
            sockets=tuple(sock.value for sock in HumanoidSocket),
        )

    def execute(self, cmd: GenerateHumanoidCommand) -> HumanoidResponseDTO:
        if not isinstance(cmd, GenerateHumanoidCommand) or not isinstance(cmd.spec, HumanoidSpec):
            raise ProValidationError("GenerateHumanoidCommand with a valid HumanoidSpec is required.")

        # Validate Phase 2 catalog presets and accessory paths before allocating output directories.
        self._catalog.resolve_outfit_dir(cmd.spec.outfit_preset)
        self._catalog.resolve_hair_dir(cmd.spec.hair_preset)
        for binding in cmd.spec.socket_accessories:
            if not binding.asset_path.is_file():
                raise ProValidationError(
                    f"Accessory file for socket '{binding.socket.value}' does not exist: {binding.asset_path.name}."
                )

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
            outfit_preset=metrics.outfit_preset,
            hair_preset=metrics.hair_preset,
            wardrobe_pieces=metrics.wardrobe_pieces,
            cloth_pin_meshes=metrics.cloth_pin_meshes,
            attached_sockets=metrics.attached_sockets,
            bake_team_colors=metrics.bake_team_colors,
            bone_names=metrics.bone_names,
        )


__all__ = ["GenerateHumanoidUseCase"]
