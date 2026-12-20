"""GameCreatureUseCase: 4-view prep -> high-poly -> quad_cpp low-poly -> albedo -> PBR bake -> GLB/FBX."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from pro_studio.application.dtos import GameCreatureCommand, GameCreatureResponseDTO
from pro_studio.domain.errors import ProEngineUnavailableError, ProValidationError
from pro_studio.domain.game_creature import (
    GAME_CREATURE_CHROMA_BOOST,
    AlbedoProjectionRequest,
    GameCreatureConfig,
    PbrBakeRequest,
    TextureSource,
)
from pro_studio.domain.ports import (
    AlbedoProjectionPort,
    CreatureRetopologyPort,
    GameCreatureRepositoryPort,
    GameCreatureShapePort,
    MultiViewPreparationPort,
    OperationProgressPort,
    PbrBakeExportPort,
    TexturePainterPort,
)

REQUIRED_VIEW_SLOTS: tuple[str, ...] = ("front", "back", "left", "right")


def _face_count(mesh: Any) -> int:
    """Best-effort face count for an opaque high-poly mesh object."""
    faces = getattr(mesh, "faces", None)
    if faces is None:
        return 0
    try:
        return int(len(faces))
    except TypeError:
        return 0


class GameCreatureUseCase:
    """Orchestrates the game-ready `game_creature` pipeline strictly through Pro domain ports."""

    def __init__(
        self,
        *,
        views: MultiViewPreparationPort,
        shape_generator_provider: Callable[[], GameCreatureShapePort],
        retopologizer: CreatureRetopologyPort,
        albedo_projector: AlbedoProjectionPort,
        pbr_baker: PbrBakeExportPort,
        repository: GameCreatureRepositoryPort,
        texture_painter: Optional[TexturePainterPort] = None,
        progress: Optional[OperationProgressPort] = None,
        gpu_lock: Optional[threading.Lock] = None,
    ) -> None:
        self._views = views
        self._shape_generator_provider = shape_generator_provider
        self._retopologizer = retopologizer
        self._albedo_projector = albedo_projector
        self._pbr_baker = pbr_baker
        self._repository = repository
        self._texture_painter = texture_painter
        self._progress = progress
        self._gpu_lock = gpu_lock or threading.Lock()

    def _start(self, stage: str, detail: str) -> None:
        if self._progress is not None:
            self._progress.start(stage=stage, detail=detail)

    def _update(self, stage: str, *, percent: float, detail: str) -> None:
        if self._progress is not None:
            self._progress.update(stage=stage, percent=percent, stage_percent=0.0, detail=detail)

    def _finish(self, stage: str, detail: str) -> None:
        if self._progress is not None:
            self._progress.finish(stage=stage, detail=detail)

    def execute(self, cmd: GameCreatureCommand) -> GameCreatureResponseDTO:
        cfg = getattr(cmd, "config", None)
        if not isinstance(cfg, GameCreatureConfig):
            raise ProValidationError("GameCreatureCommand.config must be a GameCreatureConfig.")
        started = time.perf_counter()
        self._start("Preparing 4 views", "2x2 turnaround split, segmentation & 1024px alignment")
        try:
            bundle = self._views.prepare(
                primary_image=cmd.primary_image,
                extra_images=dict(cmd.extra_images or {}),
                turnaround_sheet=bool(cmd.turnaround_sheet),
                swap_left_right=bool(cmd.swap_left_right),
                remove_bg=bool(cmd.remove_bg),
            )
            available = set(getattr(bundle, "slot_names", ()) or ())
            missing = [slot for slot in REQUIRED_VIEW_SLOTS if slot not in available]
            if missing:
                raise ProValidationError(
                    "game_creature requires 4 views (front, back, left, right); missing: "
                    + ", ".join(missing) + "."
                )
            asset_id = self._repository.allocate_asset_id()
            views_dir = self._repository.save_views(asset_id, bundle)
            image_dict = bundle.as_image_dict()

            self._update(
                "Generating High-Poly (Hunyuan3D-2mv)",
                percent=12.0,
                detail=f"resolution={int(cfg.resolution)}, steps={cfg.steps}, seed={cfg.seed}",
            )
            with self._gpu_lock:
                shape_generator = self._shape_generator_provider()
                try:
                    high_mesh = shape_generator.generate_multiview(
                        image_dict,
                        resolution=int(cfg.resolution),
                        steps=cfg.steps,
                        guidance_scale=cfg.guidance_scale,
                        seed=cfg.seed,
                        clean_mesh=True,
                    )
                finally:
                    shape_generator.unload()
            high_poly_faces = _face_count(high_mesh)
            high_poly_path = self._repository.save_high_poly(asset_id, high_mesh)

            self._update(
                "Low-Poly Retopology (quad_cpp)",
                percent=55.0,
                detail=f"target_quads={cfg.target_quads}, crease_angle_deg=180.0",
            )
            low_mesh, metrics = self._retopologizer.retopologize_to_quads(
                high_mesh, target_quads=int(cfg.target_quads)
            )
            del high_mesh
            low_poly_path = self._repository.save_low_poly(asset_id, low_mesh)
            del low_mesh

            asset_dir = self._repository.prepare_asset_dir(asset_id)
            albedo_png = asset_dir / f"{asset_id}_albedo.png"
            projected_blend: Optional[Path] = None
            low_poly_for_bake: Optional[Path] = None
            if cfg.texture_source is TextureSource.HUNYUAN_PAINT:
                albedo_png, low_poly_for_bake = self._paint_albedo(asset_id, low_poly_path, asset_dir)
            else:
                projected_blend = asset_dir / f"{asset_id}_projected.blend"
                albedo_png = self._project_albedo(
                    asset_id, low_poly_path, views_dir, projected_blend, albedo_png
                )

            out_glb = asset_dir / f"{asset_id}.glb"
            out_normal = asset_dir / f"{asset_id}_normal.png"
            out_ao = asset_dir / f"{asset_id}_ao.png"
            out_fbx = asset_dir / f"{asset_id}.fbx" if cfg.export_fbx else None
            self._update(
                "Baking PBR High-to-Low (Cycles CPU)",
                percent=80.0,
                detail=(
                    f"normal {cfg.pbr.normal_map_size}px, AO {cfg.pbr.ao_samples} samples, "
                    f"roughness {cfg.roughness_style.roughness:.2f}"
                ),
            )
            artifacts = self._pbr_baker.bake_and_export(
                PbrBakeRequest(
                    high_poly_path=high_poly_path,
                    albedo_png_path=albedo_png,
                    out_glb_path=out_glb,
                    out_normal_png_path=out_normal,
                    out_ao_png_path=out_ao,
                    projected_blend_path=projected_blend,
                    low_poly_path=low_poly_for_bake,
                    out_fbx_path=out_fbx,
                    roughness=cfg.roughness_style.roughness,
                    height_m=float(cfg.height_m),
                    pbr=cfg.pbr,
                )
            )
            if not Path(artifacts.glb_path).is_file():
                raise ProEngineUnavailableError("PBR bake did not produce the GLB export.")
        except Exception:
            self._finish("Failed", "")
            raise

        elapsed = round(time.perf_counter() - started, 2)
        self._finish("Completed", Path(artifacts.glb_path).name)
        return self._build_response(
            asset_id=asset_id,
            cfg=cfg,
            artifacts=artifacts,
            metrics=metrics,
            high_poly_faces=high_poly_faces,
            albedo_png=albedo_png,
            low_poly_path=low_poly_path,
            elapsed=elapsed,
        )

    def _project_albedo(
        self,
        asset_id: str,
        low_poly_path: Path,
        views_dir: Path,
        projected_blend: Path,
        albedo_png: Path,
    ) -> Path:
        self._update(
            "Albedo Projection (4-view Blender)",
            percent=68.0,
            detail="ortho cameras, VisMask & EMIT bake",
        )
        albedo_path = Path(
            self._albedo_projector.project_albedo(
                AlbedoProjectionRequest(
                    low_poly_path=Path(low_poly_path),
                    views_dir=Path(views_dir),
                    prefix=asset_id,
                    out_projected_blend_path=projected_blend,
                    out_albedo_png_path=albedo_png,
                    chroma_boost=GAME_CREATURE_CHROMA_BOOST,
                )
            )
        )
        if not albedo_path.is_file():
            raise ProEngineUnavailableError("Albedo projection did not produce an albedo texture.")
        return albedo_path

    def _paint_albedo(
        self, asset_id: str, low_poly_path: Path, asset_dir: Path
    ) -> tuple[Path, Path]:
        if self._texture_painter is None:
            raise ProEngineUnavailableError("Hunyuan3D-Paint texture painter is not configured.")
        self._update(
            "Texturing Low-Poly (Hunyuan3D-Paint)",
            percent=68.0,
            detail="UV wrap + reference-view paint",
        )
        refs = [
            Path(self._repository.view_image_path(asset_id, slot))
            for slot in REQUIRED_VIEW_SLOTS
        ]
        with self._gpu_lock:
            painted = self._texture_painter.paint_mesh(
                Path(low_poly_path), refs, asset_dir
            )
        painted_mesh = Path(painted.painted_mesh_path)
        if not painted_mesh.is_file():
            raise ProEngineUnavailableError("Hunyuan3D-Paint did not produce a painted mesh.")
        albedo = painted.albedo_png_path
        if albedo is None or not Path(albedo).is_file():
            raise ProEngineUnavailableError("Hunyuan3D-Paint did not produce an albedo texture.")
        return Path(albedo), painted_mesh

    def _build_response(
        self,
        *,
        asset_id: str,
        cfg: GameCreatureConfig,
        artifacts: Any,
        metrics: Any,
        high_poly_faces: int,
        albedo_png: Path,
        low_poly_path: Path,
        elapsed: float,
    ) -> GameCreatureResponseDTO:
        quad_count = int(getattr(metrics, "quad_count", 0) or 0)
        tri_count = int(getattr(metrics, "tri_count", 0) or 0)
        triangle_equivalent = tri_count + 2 * quad_count
        max_triangles = cfg.preset.max_triangles
        low_faces = int(getattr(metrics, "faces", quad_count + tri_count) or 0)
        topology_fn = getattr(metrics, "to_topology_dict", None)
        topology = dict(topology_fn()) if callable(topology_fn) else {
            "retopo_mode": "quad_cpp",
            "quad_count": quad_count,
            "tri_count": tri_count,
        }
        fbx_url = (
            self._repository.public_url(asset_id, Path(artifacts.fbx_path).name)
            if artifacts.fbx_path is not None
            else None
        )
        glb_name = Path(artifacts.glb_path).name
        return GameCreatureResponseDTO(
            id=asset_id,
            entity_type=cfg.entity_type.value,
            target_engine=cfg.target_engine.value,
            format="glb",
            filename=glb_name,
            download_url=self._repository.public_url(asset_id, glb_name),
            low_poly_url=self._repository.public_url(asset_id, Path(low_poly_path).name),
            albedo_url=self._repository.public_url(asset_id, Path(albedo_png).name),
            normal_url=self._repository.public_url(asset_id, Path(artifacts.normal_map_path).name),
            ao_url=self._repository.public_url(asset_id, Path(artifacts.ao_map_path).name),
            fbx_url=fbx_url,
            texture_source=cfg.texture_source.value,
            roughness=cfg.roughness_style.roughness,
            height_m=float(cfg.height_m),
            high_poly_faces=int(high_poly_faces),
            low_poly_faces=low_faces,
            quad_count=quad_count,
            tri_count=tri_count,
            triangle_equivalent=triangle_equivalent,
            max_triangles=max_triangles,
            within_triangle_budget=triangle_equivalent <= max_triangles,
            quad_ratio=round(float(getattr(metrics, "quad_ratio", 0.0) or 0.0), 4),
            is_watertight=bool(getattr(metrics, "is_watertight", False)),
            is_manifold=bool(getattr(metrics, "is_manifold", False)),
            seconds=elapsed,
            topology=topology,
        )
