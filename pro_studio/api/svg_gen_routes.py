"""Isolated FastAPI router for standalone raster-to-SVG generation."""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from pro_studio.application.svg_gen_dtos import (
    GenerateSvgCommand,
    svg_gen_result_to_dict,
)
from pro_studio.application.use_cases.generate_svg import GenerateSvgUseCase
from pro_studio.domain.errors import ProDomainError, ProValidationError
from pro_studio.domain.svg_gen import (
    MAX_AREA_PX,
    MAX_COLOR_COUNT,
    MAX_CUTOUT_WIDTH_PX,
    MAX_DETAIL_THRESHOLD,
    MAX_PRECISION,
    MAX_SIMPLIFY_TOLERANCE,
    MAX_STROKE_WIDTH,
    MAX_THRESHOLD,
    MIN_AREA_PX,
    MIN_COLOR_COUNT,
    MIN_CUTOUT_WIDTH_PX,
    MIN_DETAIL_THRESHOLD,
    MIN_PRECISION,
    MIN_SIMPLIFY_TOLERANCE,
    MIN_STROKE_WIDTH,
    MIN_THRESHOLD,
    SvgGenConfig,
    SvgInteriorMode,
    SvgMode,
    SvgViewBoxPreset,
)

_MODE_LABELS: dict[SvgMode, str] = {
    SvgMode.MONO_ICON: "Mono Icon",
    SvgMode.MULTICOLOR: "Multicolor",
    SvgMode.OUTLINE: "Outline",
}

_VIEWBOX_LABELS: dict[SvgViewBoxPreset, str] = {
    SvgViewBoxPreset.ICON_24: "24x24",
    SvgViewBoxPreset.ICON_32: "32x32",
    SvgViewBoxPreset.ICON_64: "64x64",
    SvgViewBoxPreset.ORIGINAL: "Original",
}

_INTERIOR_MODE_LABELS: dict[SvgInteriorMode, str] = {
    SvgInteriorMode.SILHOUETTE: "Silhouette only",
    SvgInteriorMode.LUMA_CUTOUT: "Luma cutout",
    SvgInteriorMode.COLOR_EDGES: "Color edges (RGB)",
}

_PREVIEW_BACKDROPS: tuple[str, ...] = ("checker", "light", "dark")


class SvgGenResponse(BaseModel):
    asset_id: str
    filename: str
    svg_url: str
    svg_content: str
    viewbox: str
    path_count: int
    byte_size: int
    mode: str
    detected_colors: list[str]
    backend_used: str
    warning: Optional[str] = None


def _parse_color_count(raw_value: str) -> int | None:
    text = raw_value.strip().lower()
    if text in ("", "auto", "none"):
        return None
    try:
        return int(text)
    except ValueError as exc:
        raise ProValidationError(
            "color_count must be 'auto' or an integer between "
            f"{MIN_COLOR_COUNT} and {MAX_COLOR_COUNT}."
        ) from exc


def _parse_interior_params(
    *,
    interior_mode: str,
    detail_threshold: float,
    cutout_width_px: float,
) -> tuple[SvgInteriorMode, float, float]:
    try:
        parsed_interior = SvgInteriorMode(interior_mode.strip().lower())
    except ValueError as exc:
        valid = ", ".join(m.value for m in SvgInteriorMode)
        raise HTTPException(
            status_code=400,
            detail=f"interior_mode must be one of: {valid}.",
        ) from exc

    parsed_detail = float(detail_threshold)
    if not (MIN_DETAIL_THRESHOLD <= parsed_detail <= MAX_DETAIL_THRESHOLD):
        raise HTTPException(
            status_code=400,
            detail=(
                f"detail_threshold must be between "
                f"{MIN_DETAIL_THRESHOLD} and {MAX_DETAIL_THRESHOLD}."
            ),
        )

    parsed_width = float(cutout_width_px)
    if not (MIN_CUTOUT_WIDTH_PX <= parsed_width <= MAX_CUTOUT_WIDTH_PX):
        raise HTTPException(
            status_code=400,
            detail=(
                f"cutout_width_px must be between "
                f"{MIN_CUTOUT_WIDTH_PX} and {MAX_CUTOUT_WIDTH_PX}."
            ),
        )

    return (parsed_interior, parsed_detail, parsed_width)


def _build_svg_config(
    *,
    mode: str,
    remove_bg: bool,
    threshold: int,
    invert: bool,
    color_count: str,
    use_css_vars: bool,
    simplify_tolerance: float,
    min_area_px: int,
    stroke_width: float,
    viewbox_preset: str,
    use_current_color: bool,
    precision: int,
    interior_mode: SvgInteriorMode = SvgInteriorMode.SILHOUETTE,
    detail_threshold: float = 0.50,
    cutout_width_px: float = 2.0,
) -> SvgGenConfig:
    try:
        parsed_mode = SvgMode(mode.strip().lower())
    except ValueError as exc:
        valid = ", ".join(m.value for m in SvgMode)
        raise ProValidationError(f"mode must be one of: {valid}.") from exc

    try:
        parsed_viewbox = SvgViewBoxPreset(viewbox_preset.strip().lower())
    except ValueError as exc:
        valid = ", ".join(p.value for p in SvgViewBoxPreset)
        raise ProValidationError(f"viewbox_preset must be one of: {valid}.") from exc

    parsed_color_count = _parse_color_count(color_count)

    return SvgGenConfig(
        mode=parsed_mode,
        remove_bg=bool(remove_bg),
        threshold=int(threshold),
        invert=bool(invert),
        color_count=parsed_color_count,
        use_css_vars=bool(use_css_vars),
        simplify_tolerance=float(simplify_tolerance),
        min_area_px=int(min_area_px),
        stroke_width=float(stroke_width),
        viewbox_preset=parsed_viewbox,
        use_current_color=bool(use_current_color),
        precision=int(precision),
        interior_mode=interior_mode,
        detail_threshold=float(detail_threshold),
        cutout_width_px=float(cutout_width_px),
    )


def create_svg_gen_router(
    *,
    generate_svg_uc: GenerateSvgUseCase,
    logger: Optional[logging.Logger] = None,
) -> APIRouter:
    """Build the isolated ``/api/pro/svg-gen`` router (2D CPU-only)."""
    router = APIRouter(prefix="/api/pro", tags=["pro-svg-gen"])
    log = logger or logging.getLogger("pro_studio.svg_gen.api")

    @router.get("/svg-gen/options")
    def svg_gen_options():
        defaults = SvgGenConfig()
        return {
            "modes": [
                {"value": mode.value, "label": _MODE_LABELS[mode]}
                for mode in SvgMode
            ],
            "viewbox_presets": [
                {"value": preset.value, "label": _VIEWBOX_LABELS[preset]}
                for preset in SvgViewBoxPreset
            ],
            "interior_modes": [
                {"value": mode.value, "label": _INTERIOR_MODE_LABELS[mode]}
                for mode in SvgInteriorMode
            ],
            "defaults": {
                "mode": defaults.mode.value,
                "remove_bg": defaults.remove_bg,
                "threshold": defaults.threshold,
                "invert": defaults.invert,
                "color_count": "auto",
                "use_css_vars": defaults.use_css_vars,
                "simplify_tolerance": defaults.simplify_tolerance,
                "min_area_px": defaults.min_area_px,
                "stroke_width": defaults.stroke_width,
                "viewbox_preset": defaults.viewbox_preset.value,
                "use_current_color": defaults.use_current_color,
                "precision": defaults.precision,
                "interior_mode": defaults.interior_mode.value,
                "detail_threshold": defaults.detail_threshold,
                "cutout_width_px": defaults.cutout_width_px,
            },
            "ranges": {
                "threshold": [MIN_THRESHOLD, MAX_THRESHOLD],
                "color_count": [MIN_COLOR_COUNT, MAX_COLOR_COUNT],
                "simplify_tolerance": [MIN_SIMPLIFY_TOLERANCE, MAX_SIMPLIFY_TOLERANCE],
                "min_area_px": [MIN_AREA_PX, MAX_AREA_PX],
                "stroke_width": [MIN_STROKE_WIDTH, MAX_STROKE_WIDTH],
                "precision": [MIN_PRECISION, MAX_PRECISION],
                "detail_threshold": [MIN_DETAIL_THRESHOLD, MAX_DETAIL_THRESHOLD],
                "cutout_width_px": [MIN_CUTOUT_WIDTH_PX, MAX_CUTOUT_WIDTH_PX],
            },
            "preview_backdrops": list(_PREVIEW_BACKDROPS),
        }

    @router.post("/svg-gen/generate", response_model=SvgGenResponse)
    async def generate_svg(
        image: UploadFile = File(...),
        mode: str = Form(SvgMode.MONO_ICON.value),
        remove_bg: bool = Form(True),
        threshold: int = Form(128),
        invert: bool = Form(False),
        color_count: str = Form("auto"),
        use_css_vars: bool = Form(False),
        simplify_tolerance: float = Form(1.0),
        min_area_px: int = Form(16),
        stroke_width: float = Form(2.0),
        viewbox_preset: str = Form(SvgViewBoxPreset.ICON_24.value),
        use_current_color: bool = Form(True),
        precision: int = Form(2),
        interior_mode: str = Form(SvgInteriorMode.SILHOUETTE.value),
        detail_threshold: float = Form(0.50),
        cutout_width_px: float = Form(2.0),
    ):
        parsed_interior, parsed_detail, parsed_cutout_width = _parse_interior_params(
            interior_mode=interior_mode,
            detail_threshold=detail_threshold,
            cutout_width_px=cutout_width_px,
        )
        try:
            config = _build_svg_config(
                mode=mode,
                remove_bg=remove_bg,
                threshold=threshold,
                invert=invert,
                color_count=color_count,
                use_css_vars=use_css_vars,
                simplify_tolerance=simplify_tolerance,
                min_area_px=min_area_px,
                stroke_width=stroke_width,
                viewbox_preset=viewbox_preset,
                use_current_color=use_current_color,
                precision=precision,
                interior_mode=parsed_interior,
                detail_threshold=parsed_detail,
                cutout_width_px=parsed_cutout_width,
            )
        except ProValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        raw = await image.read()
        if not raw:
            raise HTTPException(status_code=400, detail="Uploaded image file is empty.")

        cmd = GenerateSvgCommand(
            image_bytes=raw,
            config=config,
            source_filename=image.filename or "icon",
        )
        log.info(
            "svg_gen request source=%s mode=%s viewbox=%s remove_bg=%s color_count=%s css_vars=%s",
            cmd.source_filename,
            config.mode.value,
            config.viewbox_preset.value,
            config.remove_bg,
            config.color_count if config.color_count is not None else "auto",
            config.use_css_vars,
        )
        try:
            result = await asyncio.to_thread(generate_svg_uc.execute, cmd)
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ProDomainError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except Exception:
            log.exception("svg_gen processing failed for %s", cmd.source_filename)
            raise HTTPException(
                status_code=500,
                detail="SVG generation failed. Check the Pro log for details.",
            )

        log.info(
            "svg_gen completed %s (mode=%s, paths=%d, colors=%d, bytes=%d, backend=%s, warning=%s)",
            result.asset_id,
            result.mode.value,
            result.path_count,
            len(result.detected_colors),
            result.byte_size,
            result.backend_used,
            bool(result.warning),
        )
        return svg_gen_result_to_dict(result)

    return router


__all__ = ["SvgGenResponse", "create_svg_gen_router"]
