"""Domain value objects and enums for the Line-to-3D printable outline pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from typing import TypeVar

from pro_studio.domain.errors import ProValidationError

EnumT = TypeVar("EnumT", bound=Enum)

MIN_TARGET_SIZE_MM: float = 10.0
MAX_TARGET_SIZE_MM: float = 400.0
MIN_WALL_THICKNESS_MM: float = 0.8
MAX_WALL_THICKNESS_MM: float = 20.0
NOZZLE_WARNING_WALL_THRESHOLD_MM: float = 1.2
MIN_HEIGHT_MM: float = 0.8
MAX_HEIGHT_MM: float = 100.0
MIN_CLEARANCE_MM: float = -2.0
MAX_CLEARANCE_MM: float = 5.0
MIN_BASE_THICKNESS_MM: float = 0.6
MAX_BASE_THICKNESS_MM: float = 10.0
MIN_SIMPLIFY_TOLERANCE: float = 0.0
MAX_SIMPLIFY_TOLERANCE: float = 5.0


class LinePrintSourceMode(str, Enum):
    """Input interpretation mode for converting 2D assets into printable outlines."""

    LOGO_SOLID = "logo_solid"
    LOGO_OUTLINE = "logo_outline"
    PHOTO_LINEART = "photo_lineart"


class MeasureMode(str, Enum):
    """Edge reference used when scaling geometry to target_size_mm."""

    OUTER = "outer"
    INNER = "inner"
    CENTER = "center"


class MeasureAxis(str, Enum):
    """Axis measured when applying target_size_mm."""

    WIDTH = "width"
    HEIGHT = "height"
    MAX_DIM = "max_dim"


class MountStyle(str, Enum):
    """Physical mounting geometry generated for the exported STL."""

    CUTOUT = "cutout"
    STAND = "stand"
    PLAQUE = "plaque"


class LineArtDetail(str, Enum):
    """Detail preset controlling photo line-art edge extraction."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


def _coerce_enum(value: object, enum_cls: type[EnumT], field_name: str) -> EnumT:
    if isinstance(value, enum_cls):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        for member in enum_cls:
            if member.value == normalized:
                return member
    allowed = ", ".join(member.value for member in enum_cls)
    raise ProValidationError(
        f"Invalid {field_name} '{value}'. Allowed values: {allowed}."
    )


def _validate_finite_float(value: object, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProValidationError(f"{field_name} must be a finite number.")
    result = float(value)
    if not math.isfinite(result):
        raise ProValidationError(f"{field_name} must be a finite number.")
    return result


def _validate_range(
    value: object,
    min_value: float,
    max_value: float,
    field_name: str,
) -> float:
    result = _validate_finite_float(value, field_name)
    if result < min_value or result > max_value:
        raise ProValidationError(
            f"{field_name} must be between {min_value} and {max_value} (got {result})."
        )
    return result


def _validate_non_negative_int(value: object, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ProValidationError(f"{field_name} must be a non-negative integer.")
    return value


def _validate_non_empty_str(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ProValidationError(f"{field_name} must be a non-empty string.")
    return value


@dataclass(frozen=True)
class LinePrintSpec:
    """Validated parametric specification for 2D-to-STL printable outline generation."""

    source_mode: LinePrintSourceMode
    target_size_mm: float
    measure_axis: MeasureAxis = MeasureAxis.MAX_DIM
    measure_mode: MeasureMode = MeasureMode.OUTER
    wall_thickness_mm: float = 2.0
    height_mm: float = 4.0
    clearance_mm: float = 0.0
    mount_style: MountStyle = MountStyle.CUTOUT
    base_thickness_mm: float = 2.0
    simplify_tolerance: float = 0.2
    remove_bg: bool = True
    lineart_detail: LineArtDetail = LineArtDetail.MEDIUM

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "source_mode",
            _coerce_enum(self.source_mode, LinePrintSourceMode, "source_mode"),
        )
        object.__setattr__(
            self,
            "target_size_mm",
            _validate_range(
                self.target_size_mm,
                MIN_TARGET_SIZE_MM,
                MAX_TARGET_SIZE_MM,
                "target_size_mm",
            ),
        )
        object.__setattr__(
            self,
            "measure_axis",
            _coerce_enum(self.measure_axis, MeasureAxis, "measure_axis"),
        )
        object.__setattr__(
            self,
            "measure_mode",
            _coerce_enum(self.measure_mode, MeasureMode, "measure_mode"),
        )
        object.__setattr__(
            self,
            "wall_thickness_mm",
            _validate_range(
                self.wall_thickness_mm,
                MIN_WALL_THICKNESS_MM,
                MAX_WALL_THICKNESS_MM,
                "wall_thickness_mm",
            ),
        )
        object.__setattr__(
            self,
            "height_mm",
            _validate_range(
                self.height_mm,
                MIN_HEIGHT_MM,
                MAX_HEIGHT_MM,
                "height_mm",
            ),
        )
        object.__setattr__(
            self,
            "clearance_mm",
            _validate_range(
                self.clearance_mm,
                MIN_CLEARANCE_MM,
                MAX_CLEARANCE_MM,
                "clearance_mm",
            ),
        )
        object.__setattr__(
            self,
            "mount_style",
            _coerce_enum(self.mount_style, MountStyle, "mount_style"),
        )
        object.__setattr__(
            self,
            "base_thickness_mm",
            _validate_range(
                self.base_thickness_mm,
                MIN_BASE_THICKNESS_MM,
                MAX_BASE_THICKNESS_MM,
                "base_thickness_mm",
            ),
        )
        object.__setattr__(
            self,
            "simplify_tolerance",
            _validate_range(
                self.simplify_tolerance,
                MIN_SIMPLIFY_TOLERANCE,
                MAX_SIMPLIFY_TOLERANCE,
                "simplify_tolerance",
            ),
        )
        if not isinstance(self.remove_bg, bool):
            raise ProValidationError("remove_bg must be a boolean.")
        object.__setattr__(
            self,
            "lineart_detail",
            _coerce_enum(self.lineart_detail, LineArtDetail, "lineart_detail"),
        )

    @property
    def warnings(self) -> tuple[str, ...]:
        """Return deterministic printability warnings derived from this spec."""
        return self.collect_warnings()

    def collect_warnings(self) -> tuple[str, ...]:
        """Emit nozzle warnings when wall thickness is below 1.2 mm."""
        items: list[str] = []
        if self.wall_thickness_mm < NOZZLE_WARNING_WALL_THRESHOLD_MM:
            items.append(
                f"Thin wall ({self.wall_thickness_mm:.2f} mm < "
                f"{NOZZLE_WARNING_WALL_THRESHOLD_MM:.1f} mm): may be fragile or "
                "require a fine nozzle (< 0.4 mm)."
            )
        return tuple(items)


@dataclass(frozen=True)
class LinePrintPreviewResult:
    """2D preview payload and dimensional metrics in millimeters."""

    svg_content: str
    outer_width_mm: float
    outer_height_mm: float
    inner_span_mm: float
    island_count: int
    has_floating_islands: bool
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.svg_content, str):
            raise ProValidationError("svg_content must be a string.")
        outer_w = _validate_finite_float(self.outer_width_mm, "outer_width_mm")
        outer_h = _validate_finite_float(self.outer_height_mm, "outer_height_mm")
        inner_span = _validate_finite_float(self.inner_span_mm, "inner_span_mm")
        if outer_w < 0.0:
            raise ProValidationError("outer_width_mm must be non-negative.")
        if outer_h < 0.0:
            raise ProValidationError("outer_height_mm must be non-negative.")
        if inner_span < 0.0:
            raise ProValidationError("inner_span_mm must be non-negative.")
        object.__setattr__(self, "outer_width_mm", outer_w)
        object.__setattr__(self, "outer_height_mm", outer_h)
        object.__setattr__(self, "inner_span_mm", inner_span)
        object.__setattr__(
            self,
            "island_count",
            _validate_non_negative_int(self.island_count, "island_count"),
        )
        if not isinstance(self.has_floating_islands, bool):
            raise ProValidationError("has_floating_islands must be a boolean.")
        if isinstance(self.warnings, str) or not isinstance(self.warnings, (tuple, list)):
            raise ProValidationError("warnings must be a tuple of strings.")
        normalized_warnings = tuple(str(w) for w in self.warnings)
        object.__setattr__(self, "warnings", normalized_warnings)


@dataclass(frozen=True)
class LinePrintArtifacts:
    """Persisted STL/SVG export artifacts and mesh printability metrics."""

    asset_id: str
    stl_path: str
    svg_path: str
    metrics: LinePrintPreviewResult
    is_watertight: bool
    triangle_count: int

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.asset_id, "asset_id")
        _validate_non_empty_str(self.stl_path, "stl_path")
        _validate_non_empty_str(self.svg_path, "svg_path")
        if not isinstance(self.metrics, LinePrintPreviewResult):
            raise ProValidationError("metrics must be a LinePrintPreviewResult.")
        if not isinstance(self.is_watertight, bool):
            raise ProValidationError("is_watertight must be a boolean.")
        object.__setattr__(
            self,
            "triangle_count",
            _validate_non_negative_int(self.triangle_count, "triangle_count"),
        )
