"""Pro domain ports (Protocol interfaces) isolating use cases from concrete adapters."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from pro_studio.domain.game_creature import (
    AlbedoProjectionRequest,
    PaintArtifacts,
    PbrBakeArtifacts,
    PbrBakeRequest,
)


@runtime_checkable
class MultiViewPreparationPort(Protocol):
    """Splits/segments/delights/normalizes uploaded views into the 1024x1024 contract."""

    def prepare(
        self,
        *,
        primary_image: Any,
        extra_images: dict[str, Any],
        turnaround_sheet: bool,
        swap_left_right: bool,
        remove_bg: bool,
    ) -> Any:
        ...


@runtime_checkable
class GameCreatureShapePort(Protocol):
    """Generates the HighPolyMesh from the 4 normalized views and owns its teardown."""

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
        ...

    def unload(self) -> None:
        ...


@runtime_checkable
class CreatureRetopologyPort(Protocol):
    """Converts the HighPolyMesh into a low-poly quad mesh (crease_angle_deg = 180.0)."""

    def retopologize_to_quads(self, mesh: Any, *, target_quads: int) -> tuple[Any, Any]:
        ...

    def is_ready(self) -> bool:
        ...


@runtime_checkable
class AlbedoProjectionPort(Protocol):
    """Projects the 4 views onto the low-poly UVs and returns the baked albedo PNG path."""

    def project_albedo(self, request: AlbedoProjectionRequest) -> Path:
        ...


@runtime_checkable
class PbrBakeExportPort(Protocol):
    """Bakes Normal/AO High-to-Low and exports the final GLB (+ optional FBX)."""

    def bake_and_export(self, request: PbrBakeRequest) -> PbrBakeArtifacts:
        ...


@runtime_checkable
class TexturePainterPort(Protocol):
    """Optional Hunyuan3D-Paint texture source for the low-poly mesh."""

    def paint_mesh(
        self,
        mesh_path: Path,
        reference_images: list[Path],
        output_dir: Path,
    ) -> PaintArtifacts:
        ...


@runtime_checkable
class GameCreatureRepositoryPort(Protocol):
    """UUID-safe persistence of Pro game_creature intermediate and final artifacts."""

    def allocate_asset_id(self) -> str:
        ...

    def prepare_asset_dir(self, asset_id: str) -> Path:
        ...

    def save_views(self, asset_id: str, bundle: Any) -> Path:
        ...

    def view_image_path(self, asset_id: str, slot: str) -> Path:
        ...

    def save_high_poly(self, asset_id: str, mesh: Any) -> Path:
        ...

    def save_low_poly(self, asset_id: str, mesh: Any) -> Path:
        ...

    def public_url(self, asset_id: str, filename: str) -> str:
        ...


@runtime_checkable
class PromptEnhancementPort(Protocol):
    """Optional LLM prompt refiner (Gemini); the deterministic template is the $0 default."""

    def enhance_prompt(self, base_prompt: str) -> str:
        ...


@runtime_checkable
class TurnaroundImagePort(Protocol):
    """Optional AI turnaround sheet generator (Gemini image model)."""

    def generate_turnaround_image(self, prompt: str) -> bytes:
        ...


@runtime_checkable
class OperationProgressPort(Protocol):
    """Progress sink (structured like Free's ProgressTracker) for live UI polling."""

    def start(self, stage: str = ..., detail: str = ...) -> None:
        ...

    def update(
        self,
        *,
        stage: str,
        percent: float,
        stage_percent: float = ...,
        detail: str = ...,
    ) -> None:
        ...

    def finish(self, stage: str = ..., detail: str = ...) -> None:
        ...
