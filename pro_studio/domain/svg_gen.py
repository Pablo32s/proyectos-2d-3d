"""Domain value objects and enums for the standalone Raster-to-SVG generator."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from enum import Enum

from pro_studio.domain.errors import ProValidationError

MIN_THRESHOLD: int = 1
MAX_THRESHOLD: int = 254
MIN_COLOR_COUNT: int = 2
MAX_COLOR_COUNT: int = 12
MIN_SIMPLIFY_TOLERANCE: float = 0.0
MAX_SIMPLIFY_TOLERANCE: float = 10.0
MIN_AREA_PX: int = 1
MAX_AREA_PX: int = 10000
MIN_STROKE_WIDTH: float = 0.5
MAX_STROKE_WIDTH: float = 12.0
MIN_PRECISION: int = 0
MAX_PRECISION: int = 4
MIN_DETAIL_THRESHOLD: float = 0.05
MAX_DETAIL_THRESHOLD: float = 0.95
MIN_CUTOUT_WIDTH_PX: float = 0.5
MAX_CUTOUT_WIDTH_PX: float = 12.0

_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


class SvgMode(str, Enum):
    """Supported raster-to-SVG vectorization modes."""

    MONO_ICON = "mono_icon"
    MULTICOLOR = "multicolor"
    OUTLINE = "outline"


class SvgViewBoxPreset(str, Enum):
    """Target viewBox normalization presets for generated SVG assets."""

    ORIGINAL = "original"
    ICON_24 = "icon_24"
    ICON_32 = "icon_32"
    ICON_64 = "icon_64"


class SvgInteriorMode(str, Enum):
    """Interior detail extraction strategy for mono_icon and outline modes."""

    SILHOUETTE = "silhouette"
    LUMA_CUTOUT = "luma_cutout"
    COLOR_EDGES = "color_edges"


def _require_bool(value: object, field_name: str) -> None:
    if not isinstance(value, bool):
        raise ProValidationError(f"{field_name} must be a boolean.")


def _require_int_range(
    value: object,
    field_name: str,
    minimum: int,
    maximum: int | None = None,
) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProValidationError(f"{field_name} must be an integer.")
    if value < minimum:
        raise ProValidationError(f"{field_name} must be >= {minimum}.")
    if maximum is not None and value > maximum:
        raise ProValidationError(f"{field_name} must be <= {maximum}.")


def _require_float_range(
    value: object,
    field_name: str,
    minimum: float,
    maximum: float,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProValidationError(f"{field_name} must be a finite number.")
    fval = float(value)
    if not math.isfinite(fval):
        raise ProValidationError(f"{field_name} must be a finite number.")
    if fval < minimum or fval > maximum:
        raise ProValidationError(
            f"{field_name} must be between {minimum} and {maximum}."
        )
    return fval


def _require_str(value: object, field_name: str) -> None:
    if not isinstance(value, str):
        raise ProValidationError(f"{field_name} must be a string.")


@dataclass(frozen=True)
class SvgGenConfig:
    """Immutable configuration controlling raster-to-SVG vectorization."""

    mode: SvgMode = SvgMode.MONO_ICON
    remove_bg: bool = True
    threshold: int = 128
    invert: bool = False
    color_count: int | None = None
    use_css_vars: bool = False
    simplify_tolerance: float = 1.0
    min_area_px: int = 16
    stroke_width: float = 2.0
    viewbox_preset: SvgViewBoxPreset = SvgViewBoxPreset.ICON_24
    use_current_color: bool = True
    precision: int = 2
    interior_mode: SvgInteriorMode = SvgInteriorMode.SILHOUETTE
    detail_threshold: float = 0.50
    cutout_width_px: float = 2.0

    def __post_init__(self) -> None:
        if not isinstance(self.mode, SvgMode):
            raise ProValidationError("mode must be a valid SvgMode.")
        _require_bool(self.remove_bg, "remove_bg")
        _require_int_range(self.threshold, "threshold", MIN_THRESHOLD, MAX_THRESHOLD)
        _require_bool(self.invert, "invert")
        if self.color_count is not None:
            _require_int_range(
                self.color_count,
                "color_count",
                MIN_COLOR_COUNT,
                MAX_COLOR_COUNT,
            )
        _require_bool(self.use_css_vars, "use_css_vars")
        simplify_tolerance = _require_float_range(
            self.simplify_tolerance,
            "simplify_tolerance",
            MIN_SIMPLIFY_TOLERANCE,
            MAX_SIMPLIFY_TOLERANCE,
        )
        _require_int_range(self.min_area_px, "min_area_px", MIN_AREA_PX, MAX_AREA_PX)
        stroke_width = _require_float_range(
            self.stroke_width,
            "stroke_width",
            MIN_STROKE_WIDTH,
            MAX_STROKE_WIDTH,
        )
        if not isinstance(self.viewbox_preset, SvgViewBoxPreset):
            raise ProValidationError(
                "viewbox_preset must be a valid SvgViewBoxPreset."
            )
        _require_bool(self.use_current_color, "use_current_color")
        _require_int_range(self.precision, "precision", MIN_PRECISION, MAX_PRECISION)
        if not isinstance(self.interior_mode, SvgInteriorMode):
            raise ProValidationError(
                "interior_mode must be a valid SvgInteriorMode."
            )
        detail_threshold = _require_float_range(
            self.detail_threshold,
            "detail_threshold",
            MIN_DETAIL_THRESHOLD,
            MAX_DETAIL_THRESHOLD,
        )
        cutout_width_px = _require_float_range(
            self.cutout_width_px,
            "cutout_width_px",
            MIN_CUTOUT_WIDTH_PX,
            MAX_CUTOUT_WIDTH_PX,
        )

        object.__setattr__(self, "simplify_tolerance", simplify_tolerance)
        object.__setattr__(self, "stroke_width", stroke_width)
        object.__setattr__(self, "detail_threshold", detail_threshold)
        object.__setattr__(self, "cutout_width_px", cutout_width_px)


@dataclass(frozen=True)
class SvgGenResult:
    """Immutable result describing a generated web-ready SVG asset."""

    asset_id: str
    filename: str
    svg_content: str
    svg_url: str
    viewbox: str
    path_count: int
    byte_size: int
    mode: SvgMode
    detected_colors: tuple[str, ...] = ()
    backend_used: str = ""
    warning: str | None = None

    def __post_init__(self) -> None:
        _require_str(self.asset_id, "asset_id")
        _require_str(self.filename, "filename")
        _require_str(self.svg_content, "svg_content")
        _require_str(self.svg_url, "svg_url")
        _require_str(self.viewbox, "viewbox")
        _require_int_range(self.path_count, "path_count", 0)
        _require_int_range(self.byte_size, "byte_size", 0)
        if not isinstance(self.mode, SvgMode):
            raise ProValidationError("mode must be a valid SvgMode.")
        if not isinstance(self.detected_colors, tuple):
            raise ProValidationError(
                "detected_colors must be a tuple of #RRGGBB hex strings."
            )
        normalized_colors: list[str] = []
        for color in self.detected_colors:
            if not isinstance(color, str) or not _HEX_COLOR_RE.match(color):
                raise ProValidationError(
                    f"Invalid hex color '{color}' in detected_colors; expected #RRGGBB."
                )
            normalized_colors.append(color.upper())
        object.__setattr__(self, "detected_colors", tuple(normalized_colors))
        _require_str(self.backend_used, "backend_used")
        if self.warning is not None:
            _require_str(self.warning, "warning")
