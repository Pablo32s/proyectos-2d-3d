"""Read-only adapters wrapping Free (`hunyuan3d-local-studio`) engines for `game_creature`.

Every class here delegates to the Free submodule through read-only imports and translates
Free domain errors into the Pro error hierarchy. Nothing is written inside the submodule.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from pro_studio.domain.errors import ProEngineUnavailableError, ProValidationError
from pro_studio.domain.game_creature import PaintArtifacts
from studio.application.use_cases.prepare_views import PrepareViewsUseCase
from studio.domain.errors import (
    DomainError as FreeDomainError,
    EngineNotReadyError as FreeEngineNotReadyError,
    RetopologyError as FreeRetopologyError,
    ValidationError as FreeValidationError,
)
from studio.domain.value_objects import RetopoConfig, RetopoMode, VariantKind
from studio.infrastructure.retopo.composite_retopo import CompositeRetopologizer

logger = logging.getLogger("pro_studio.free_adapters")


class FreeMultiViewPreparationAdapter:
    """Adapts Free's ``PrepareViewsUseCase`` to Pro's ``MultiViewPreparationPort``."""

    def __init__(self, use_case: Optional[PrepareViewsUseCase] = None) -> None:
        self._use_case = use_case or PrepareViewsUseCase()

    def prepare(
        self,
        *,
        primary_image: Any,
        extra_images: dict[str, Any],
        turnaround_sheet: bool,
        swap_left_right: bool,
        remove_bg: bool,
    ) -> Any:
        try:
            bundle, _effective = self._use_case.execute(
                primary_image=primary_image,
                extra_images=dict(extra_images or {}),
                variant=VariantKind.MV,
                turnaround_sheet=bool(turnaround_sheet),
                remove_bg=bool(remove_bg),
                delight_views=True,
                normalize_views=True,
                swap_left_right=bool(swap_left_right),
            )
        except FreeValidationError as exc:
            raise ProValidationError(str(exc)) from exc
        except FreeDomainError as exc:
            raise ProEngineUnavailableError(str(exc)) from exc


        return bundle


class FreeHunyuanShapeAdapter:
    """Adapts a Free ``HunyuanEngine`` instance to Pro's ``GameCreatureShapePort``."""

    def __init__(self, engine: Any) -> None:
        self._engine = engine

    def generate_multiview(
        self,
        image_dict: dict[str, Any],
        *,
        resolution: int,
        steps: int,
        guidance_scale: float,
        seed: int,
        clean_mesh: bool,
    ) -> Any:
        try:
            return self._engine.generate(
                image_dict,
                resolution=int(resolution),
                steps=int(steps),
                guidance_scale=float(guidance_scale),
                remove_bg=False,
                clean_mesh=bool(clean_mesh),
                seed=int(seed),
                variant="mv",
                max_faces=0,
            )
        except FreeEngineNotReadyError as exc:
            raise ProEngineUnavailableError(str(exc)) from exc
        except FreeValidationError as exc:
            raise ProValidationError(str(exc)) from exc
        except FreeDomainError as exc:
            raise ProEngineUnavailableError(str(exc)) from exc


    def unload(self) -> None:
        unload = getattr(self._engine, "unload", None)
        if not callable(unload):
            return
        try:
            unload()
        except Exception:  # teardown must never mask the original pipeline error
            logger.warning("Hunyuan engine teardown raised an error", exc_info=True)


class FreeQuadRetopologyAdapter:
    """Adapts Free's ``CompositeRetopologizer`` (mode ``quad_cpp``, crease 180 deg) to Pro."""

    def __init__(self, retopologizer: Optional[CompositeRetopologizer] = None) -> None:
        self._retopologizer = retopologizer or CompositeRetopologizer()

    def is_ready(self) -> bool:
        return bool(self._retopologizer.is_cpp_ready())

    def retopologize_to_quads(self, mesh: Any, *, target_quads: int) -> tuple[Any, Any]:
        if not self.is_ready():
            raise ProEngineUnavailableError(
                "C++17 retopology engine is unavailable (expected cpp/libmesh_retopo.so in the Free checkout)."
            )
        config = RetopoConfig(
            mode=RetopoMode.QUAD_CPP,
            target_quads=int(target_quads),
            feature_angle_deg=35.0,
            crease_angle_deg=180.0,
            max_faces=0,
            clean_mesh=True,
            smooth_iterations=5,
            adaptive_curvature=0.5,
            project_surface=True,
            target_height_mm=None,
            align_to_floor=False,
        )
        try:
            return self._retopologizer.retopologize(mesh, config)
        except FreeRetopologyError as exc:
            raise ProEngineUnavailableError(str(exc)) from exc
        except FreeValidationError as exc:
            raise ProValidationError(str(exc)) from exc
        except FreeDomainError as exc:
            raise ProEngineUnavailableError(str(exc)) from exc


class FreeHunyuanPaintAdapter:
    """Adapts Free's ``HunyuanPaintAdapter`` (optional texture source) to Pro's ``TexturePainterPort``."""

    def __init__(self, painter: Any) -> None:
        self._painter = painter

    def paint_mesh(
        self,
        mesh_path: Path,
        reference_images: list[Path],
        output_dir: Path,
    ) -> PaintArtifacts:
        try:
            painted_glb = Path(self._painter.paint_mesh(mesh_path, reference_images, output_dir))
        except FreeValidationError as exc:
            raise ProValidationError(str(exc)) from exc
        except FreeDomainError as exc:
            raise ProEngineUnavailableError(str(exc)) from exc
        # Free's HunyuanPaintAdapter writes `<source_mesh_stem>_albedo.png` next to the painted GLB.
        albedo = Path(output_dir) / f"{Path(mesh_path).stem}_albedo.png"
        return PaintArtifacts(
            painted_mesh_path=painted_glb,
            albedo_png_path=albedo if albedo.is_file() else None,
        )
