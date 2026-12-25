"""Pure domain value objects and deterministic 2D reference prompt builder for B3 Print Figurine.

Strictly CPU/stdlib only: zero imports of bpy, torch, hy3dgen, or trimesh.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping, Optional

from pro_studio.domain.errors import ProValidationError

EXTRA_NOTES_MAX_LEN = 240
HEIGHT_MIN_MM = 50.0
HEIGHT_MAX_MM = 300.0
RELIEF_MIN = 0.0
RELIEF_MAX = 1.0
BASE_DIAMETER_MIN_MM = 20.0
BASE_DIAMETER_MAX_MM = 320.0
BASE_THICKNESS_MIN_MM = 1.5
BASE_THICKNESS_MAX_MM = 25.0

ALLOWED_FIGURINE_INPUT_EXTENSIONS: frozenset[str] = frozenset({".glb", ".obj"})
ALLOWED_FIGURINE_FILENAMES: frozenset[str] = frozenset(
    {"figurine.stl", "base.stl", "figurine.glb", "figurine.3mf"}
)

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WHITESPACE_RE = re.compile(r"\s+")


def _validate_float_in_range(name: str, value: Any, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProValidationError(f"{name} must be a number.")
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ProValidationError(f"{name} must be finite.")
    if not (lo <= parsed <= hi):
        raise ProValidationError(f"{name} must be between {lo} and {hi}.")
    return parsed


def _validate_non_negative_float(name: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProValidationError(f"{name} must be a number.")
    parsed = float(value)
    if not math.isfinite(parsed) or parsed < 0.0:
        raise ProValidationError(f"{name} must be a finite number >= 0.")
    return parsed


def _validate_non_negative_int(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProValidationError(f"{name} must be an integer.")
    if value < 0:
        raise ProValidationError(f"{name} must be >= 0.")
    return value


def _validate_str_tuple(name: str, raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, (list, tuple)):
        raise ProValidationError(f"{name} must be a list of strings.")
    cleaned: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise ProValidationError(f"Each {name} entry must be a string.")
        text = item.strip()
        if text:
            cleaned.append(text)
    return tuple(cleaned)


def _sanitize_extra_notes(raw: Any) -> str:
    if not isinstance(raw, str):
        raise ProValidationError("extra_notes must be a string.")
    without_ctrl = _CONTROL_CHARS_RE.sub("", raw)
    collapsed = _WHITESPACE_RE.sub(" ", without_ctrl).strip()
    if len(collapsed) > EXTRA_NOTES_MAX_LEN:
        raise ProValidationError(
            f"extra_notes must be at most {EXTRA_NOTES_MAX_LEN} characters."
        )
    return collapsed


class FigurineViewMode(str, Enum):
    """Reference sheet layout modes supported by the 2D prompt generator."""

    TURNAROUND_2X2 = "turnaround_2x2"
    SINGLE_FRONT = "single_front"

    @classmethod
    def parse(cls, value: Any) -> "FigurineViewMode":
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise ProValidationError("view_mode must be a string.")
        normalized = value.strip().lower()
        try:
            return cls(normalized)
        except ValueError as exc:
            allowed = [item.value for item in cls]
            raise ProValidationError(f"view_mode must be one of {allowed}.") from exc


class FigurineStyle(str, Enum):
    """Sculpt visual styles tailored for 3D printable collectibles."""

    RESIN_1_7 = "resin_1_7"
    ANIMATED_3D = "animated_3d"

    @classmethod
    def parse(cls, value: Any) -> "FigurineStyle":
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise ProValidationError("style must be a string.")
        normalized = value.strip().lower()
        try:
            return cls(normalized)
        except ValueError as exc:
            allowed = [item.value for item in cls]
            raise ProValidationError(f"style must be one of {allowed}.") from exc


class FigurineSubjectScope(str, Enum):
    """Which subject(s) from the source photo should appear in the 2D reference."""

    SINGLE_SUBJECT = "single_subject"
    ISOLATE_LEFT = "isolate_left"
    ISOLATE_RIGHT = "isolate_right"
    MERGED_GROUP = "merged_group"

    @classmethod
    def parse(cls, value: Any) -> "FigurineSubjectScope":
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise ProValidationError("subject_scope must be a string.")
        normalized = value.strip().lower()
        try:
            return cls(normalized)
        except ValueError as exc:
            allowed = [item.value for item in cls]
            raise ProValidationError(f"subject_scope must be one of {allowed}.") from exc


class FigurinePoseMode(str, Enum):
    """Pose strategy for structural printability vs reference faithfulness."""

    COMPACT_PRINT_FRIENDLY = "compact_print_friendly"
    KEEP_REFERENCE_POSE = "keep_reference_pose"

    @classmethod
    def parse(cls, value: Any) -> "FigurinePoseMode":
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise ProValidationError("pose_mode must be a string.")
        normalized = value.strip().lower()
        try:
            return cls(normalized)
        except ValueError as exc:
            allowed = [item.value for item in cls]
            raise ProValidationError(f"pose_mode must be one of {allowed}.") from exc


class PrinterProfile(str, Enum):
    """Target additive manufacturing technology controlling remesh/smoothing/base defaults."""

    SLA_RESIN = "sla_resin"
    FDM_FILAMENT = "fdm_filament"

    @classmethod
    def parse(cls, value: Any) -> "PrinterProfile":
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise ProValidationError("printer_profile must be a string.")
        normalized = value.strip().lower()
        try:
            return cls(normalized)
        except ValueError as exc:
            allowed = [item.value for item in cls]
            raise ProValidationError(f"printer_profile must be one of {allowed}.") from exc


class FigurineBaseMode(str, Enum):
    """Whether the optional circular plinth is boolean-merged or exported separately."""

    MERGED = "merged"
    SEPARATE = "separate"

    @classmethod
    def parse(cls, value: Any) -> "FigurineBaseMode":
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise ProValidationError("base_mode must be a string.")
        normalized = value.strip().lower()
        try:
            return cls(normalized)
        except ValueError as exc:
            allowed = [item.value for item in cls]
            raise ProValidationError(f"base_mode must be one of {allowed}.") from exc


@dataclass(frozen=True)
class PrinterProfileDefaults:
    """Default manufacturing parameters associated with a ``PrinterProfile``."""

    target_height_mm: float
    relief_strength: float
    base_thickness_mm: float
    voxel_size_min_mm: float
    voxel_size_max_mm: float
    smooth_factor: float
    smooth_iterations: int
    max_tris: int
    bottom_chamfer_mm: float


PRINTER_PROFILE_DEFAULTS: dict[PrinterProfile, PrinterProfileDefaults] = {
    PrinterProfile.SLA_RESIN: PrinterProfileDefaults(
        target_height_mm=120.0,
        relief_strength=0.35,
        base_thickness_mm=3.5,
        voxel_size_min_mm=0.18,
        voxel_size_max_mm=0.25,
        smooth_factor=0.35,
        smooth_iterations=2,
        max_tris=350_000,
        bottom_chamfer_mm=0.25,
    ),
    PrinterProfile.FDM_FILAMENT: PrinterProfileDefaults(
        target_height_mm=160.0,
        relief_strength=0.45,
        base_thickness_mm=5.0,
        voxel_size_min_mm=0.35,
        voxel_size_max_mm=0.45,
        smooth_factor=0.50,
        smooth_iterations=4,
        max_tris=200_000,
        bottom_chamfer_mm=0.60,
    ),
}


@dataclass(frozen=True)
class FigurinePromptConfig:
    """Validated immutable configuration for generating a 2D figurine reference prompt."""

    view_mode: FigurineViewMode = FigurineViewMode.TURNAROUND_2X2
    style: FigurineStyle = FigurineStyle.RESIN_1_7
    subject_scope: FigurineSubjectScope = FigurineSubjectScope.SINGLE_SUBJECT
    pose_mode: FigurinePoseMode = FigurinePoseMode.COMPACT_PRINT_FRIENDLY
    complete_cropped_lower: bool = True
    extra_notes: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "view_mode", FigurineViewMode.parse(self.view_mode))
        object.__setattr__(self, "style", FigurineStyle.parse(self.style))
        object.__setattr__(self, "subject_scope", FigurineSubjectScope.parse(self.subject_scope))
        object.__setattr__(self, "pose_mode", FigurinePoseMode.parse(self.pose_mode))
        if not isinstance(self.complete_cropped_lower, bool):
            raise ProValidationError("complete_cropped_lower must be a boolean.")
        object.__setattr__(self, "extra_notes", _sanitize_extra_notes(self.extra_notes))


@dataclass(frozen=True)
class FigurinePrintConfig:
    """Validated immutable print-preparation settings for the headless Blender worker.

    When ``target_height_mm``, ``relief_strength``, or ``base_thickness_mm`` are omitted
    (``None``), profile-specific SLA/FDM defaults are resolved automatically.
    """

    printer_profile: PrinterProfile = PrinterProfile.SLA_RESIN
    target_height_mm: Optional[float] = None
    relief_strength: Optional[float] = None
    add_base: bool = True
    base_mode: FigurineBaseMode = FigurineBaseMode.MERGED
    base_diameter_mm: Optional[float] = None
    base_thickness_mm: Optional[float] = None
    export_3mf: bool = False

    def __post_init__(self) -> None:
        profile = PrinterProfile.parse(self.printer_profile)
        defaults = PRINTER_PROFILE_DEFAULTS[profile]
        object.__setattr__(self, "printer_profile", profile)

        height_raw = defaults.target_height_mm if self.target_height_mm is None else self.target_height_mm
        object.__setattr__(
            self,
            "target_height_mm",
            _validate_float_in_range("target_height_mm", height_raw, HEIGHT_MIN_MM, HEIGHT_MAX_MM),
        )

        relief_raw = defaults.relief_strength if self.relief_strength is None else self.relief_strength
        object.__setattr__(
            self,
            "relief_strength",
            _validate_float_in_range("relief_strength", relief_raw, RELIEF_MIN, RELIEF_MAX),
        )

        if not isinstance(self.add_base, bool):
            raise ProValidationError("add_base must be a boolean.")

        object.__setattr__(self, "base_mode", FigurineBaseMode.parse(self.base_mode))

        if self.base_diameter_mm is not None:
            object.__setattr__(
                self,
                "base_diameter_mm",
                _validate_float_in_range(
                    "base_diameter_mm",
                    self.base_diameter_mm,
                    BASE_DIAMETER_MIN_MM,
                    BASE_DIAMETER_MAX_MM,
                ),
            )

        thickness_raw = (
            defaults.base_thickness_mm if self.base_thickness_mm is None else self.base_thickness_mm
        )
        object.__setattr__(
            self,
            "base_thickness_mm",
            _validate_float_in_range(
                "base_thickness_mm",
                thickness_raw,
                BASE_THICKNESS_MIN_MM,
                BASE_THICKNESS_MAX_MM,
            ),
        )

        if not isinstance(self.export_3mf, bool):
            raise ProValidationError("export_3mf must be a boolean.")

    @property
    def profile_defaults(self) -> PrinterProfileDefaults:
        return PRINTER_PROFILE_DEFAULTS[self.printer_profile]

    def to_worker_config(self) -> dict[str, Any]:
        return {
            "printer_profile": self.printer_profile.value,
            "target_height_mm": self.target_height_mm,
            "relief_strength": self.relief_strength,
            "add_base": self.add_base,
            "base_mode": self.base_mode.value,
            "base_diameter_mm": self.base_diameter_mm,
            "base_thickness_mm": self.base_thickness_mm,
            "export_3mf": self.export_3mf,
        }


@dataclass(frozen=True)
class FigurineDimensionsMm:
    """Axis-aligned bounding box dimensions of the processed figurine in millimeters."""

    x: float
    y: float
    z: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "x", _validate_non_negative_float("dimensions_mm.x", self.x))
        object.__setattr__(self, "y", _validate_non_negative_float("dimensions_mm.y", self.y))
        object.__setattr__(self, "z", _validate_non_negative_float("dimensions_mm.z", self.z))

    def to_dict(self) -> dict[str, float]:
        return {"x": self.x, "y": self.y, "z": self.z}

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "FigurineDimensionsMm":
        if not isinstance(payload, Mapping):
            raise ProValidationError("dimensions_mm must be a JSON object.")
        missing = [axis for axis in ("x", "y", "z") if axis not in payload]
        if missing:
            raise ProValidationError(f"dimensions_mm missing keys: {missing}.")
        return cls(x=payload["x"], y=payload["y"], z=payload["z"])


@dataclass(frozen=True)
class FigurineMetrics:
    """Validated bmesh geometry and export metrics reported by the figurine Blender worker."""

    is_manifold: bool
    non_manifold_edges: int
    verts: int
    tris: int
    dimensions_mm: FigurineDimensionsMm
    volume_cm3: float
    files: tuple[str, ...]
    warnings: tuple[str, ...] = ()
    relief_applied: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.is_manifold, bool):
            raise ProValidationError("is_manifold metric must be a boolean.")
        object.__setattr__(
            self,
            "non_manifold_edges",
            _validate_non_negative_int("non_manifold_edges", self.non_manifold_edges),
        )
        if self.is_manifold and self.non_manifold_edges != 0:
            raise ProValidationError(
                "is_manifold cannot be true when non_manifold_edges is greater than 0."
            )
        object.__setattr__(self, "verts", _validate_non_negative_int("verts", self.verts))
        object.__setattr__(self, "tris", _validate_non_negative_int("tris", self.tris))

        if isinstance(self.dimensions_mm, Mapping):
            object.__setattr__(
                self, "dimensions_mm", FigurineDimensionsMm.from_dict(self.dimensions_mm)
            )
        elif not isinstance(self.dimensions_mm, FigurineDimensionsMm):
            raise ProValidationError("dimensions_mm must be a FigurineDimensionsMm instance.")

        object.__setattr__(
            self, "volume_cm3", _validate_non_negative_float("volume_cm3", self.volume_cm3)
        )

        if not isinstance(self.files, (tuple, list)) or not self.files:
            raise ProValidationError("files metric must contain at least one exported filename.")
        cleaned_files: list[str] = []
        for entry in self.files:
            if (
                not isinstance(entry, str)
                or not entry
                or "/" in entry
                or "\\" in entry
                or ".." in entry
                or entry not in ALLOWED_FIGURINE_FILENAMES
            ):
                raise ProValidationError(f"Unsupported exported figurine filename: {entry!r}")
            if entry not in cleaned_files:
                cleaned_files.append(entry)
        if "figurine.stl" not in cleaned_files:
            raise ProValidationError("Exported figurine metrics must include 'figurine.stl'.")
        object.__setattr__(self, "files", tuple(cleaned_files))
        object.__setattr__(self, "warnings", _validate_str_tuple("warnings", self.warnings))
        if not isinstance(self.relief_applied, bool):
            raise ProValidationError("relief_applied metric must be a boolean.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_manifold": self.is_manifold,
            "non_manifold_edges": self.non_manifold_edges,
            "verts": self.verts,
            "tris": self.tris,
            "dimensions_mm": self.dimensions_mm.to_dict(),
            "volume_cm3": self.volume_cm3,
            "files": list(self.files),
            "warnings": list(self.warnings),
            "relief_applied": self.relief_applied,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "FigurineMetrics":
        if not isinstance(payload, Mapping):
            raise ProValidationError("Worker metrics payload must be a JSON object.")
        required = (
            "is_manifold",
            "non_manifold_edges",
            "verts",
            "tris",
            "dimensions_mm",
            "volume_cm3",
            "files",
        )
        missing = [key for key in required if key not in payload]
        if missing:
            raise ProValidationError(f"Worker metrics missing keys: {missing}.")
        raw_files = payload["files"]
        files_tuple = tuple(raw_files) if isinstance(raw_files, (list, tuple)) else ()
        raw_warnings = payload.get("warnings", ())
        if not isinstance(raw_warnings, (list, tuple)):
            raise ProValidationError("Worker metrics 'warnings' must be a list of strings.")
        raw_relief = payload.get("relief_applied", False)
        if not isinstance(raw_relief, bool):
            raise ProValidationError("Worker metrics 'relief_applied' must be a boolean.")
        return cls(
            is_manifold=payload["is_manifold"],
            non_manifold_edges=payload["non_manifold_edges"],
            verts=payload["verts"],
            tris=payload["tris"],
            dimensions_mm=FigurineDimensionsMm.from_dict(payload["dimensions_mm"]),
            volume_cm3=payload["volume_cm3"],
            files=files_tuple,
            warnings=tuple(raw_warnings),
            relief_applied=raw_relief,
        )


_STYLE_CLAUSES: dict[FigurineStyle, str] = {
    FigurineStyle.RESIN_1_7: (
        "1:7 scale semi-realistic collectible resin figurine sculpt with crisp sculpted "
        "clothing folds, clean anatomical landmarks, and smooth matte unpainted-style "
        "surface definition suitable for high-detail 3D printing"
    ),
    FigurineStyle.ANIMATED_3D: (
        "semi-realistic 3D animated film character figurine sculpt with clean appealing "
        "forms, cohesive stylized-realistic facial likeness, and smooth readable surface "
        "volumes suitable for 3D printing"
    ),
}

_SUBJECT_CLAUSES: dict[FigurineSubjectScope, str] = {
    FigurineSubjectScope.SINGLE_SUBJECT: (
        "Depict the single main subject from the reference photo cleanly isolated as one "
        "unified full-body figure."
    ),
    FigurineSubjectScope.ISOLATE_LEFT: (
        "Isolate ONLY the subject on the left side of the reference photo, completely "
        "removing all other people, animals, and background objects."
    ),
    FigurineSubjectScope.ISOLATE_RIGHT: (
        "Isolate ONLY the subject on the right side of the reference photo, completely "
        "removing all other people, animals, and background objects."
    ),
    FigurineSubjectScope.MERGED_GROUP: (
        "Depict the subjects from the reference photo (such as person and pet or close "
        "companions) positioned closely together and fused into one continuous, solid, "
        "single-piece 3D-printable volume with zero detached floating parts."
    ),
}

_POSE_CLAUSES: dict[FigurinePoseMode, str] = {
    FigurinePoseMode.COMPACT_PRINT_FRIENDLY: (
        "Use a compact, print-friendly standing pose with arms and hands kept close to "
        "the torso or resting naturally in pockets, eliminating fragile overhangs, thin "
        "gaps, or protruding limbs."
    ),
    FigurinePoseMode.KEEP_REFERENCE_POSE: (
        "Preserve the natural pose and gesture from the reference photo while reinforcing "
        "thin limbs and narrow gaps so the silhouette remains structurally solid and "
        "print-friendly without fragile overhangs."
    ),
}


def build_reference_prompt(config: FigurinePromptConfig) -> str:
    """Build a deterministic copy-ready English 2D reference prompt for 3D reconstruction."""
    if not isinstance(config, FigurinePromptConfig):
        raise ProValidationError("config must be a FigurinePromptConfig instance.")

    if config.view_mode is FigurineViewMode.TURNAROUND_2X2:
        layout_clause = (
            "Create an unbordered, unlabeled 2x2 orthographic turnaround character sheet "
            "showing four strictly aligned full-body views of the exact same subject: "
            "front view (top-left), strict 90-degree left profile (top-right), strict "
            "90-degree right profile (bottom-left), and back view (bottom-right). Each "
            "quadrant fills approximately 85% of its height with zero perspective "
            "distortion and locked horizontal alignments across head, shoulders, waist, "
            "knees, and feet."
        )
    else:
        layout_clause = (
            "Create a single full-body orthographic front view centered cleanly in the "
            "frame, filling approximately 85% of the image height with zero perspective "
            "distortion and strictly level camera framing."
        )

    lower_clause = (
        "Naturally complete any cropped legs, trousers/skirt hems, and grounded footwear "
        "in consistent proportions and matching style."
        if config.complete_cropped_lower
        else "Preserve the visible lower-body framing and footwear from the reference photo "
        "with solidly grounded soles."
    )

    parts = [
        layout_clause,
        f"Style: {_STYLE_CLAUSES[config.style]}.",
        _SUBJECT_CLAUSES[config.subject_scope],
        (
            "Proportions and likeness: strictly true-to-life human proportions (never chibi "
            "or bobblehead), faithful facial features and expression, faithful hairstyle "
            "sculpted as solid cohesive hair volumes with no loose thin strands or flyaways."
        ),
        (
            f"Pose and printability: {_POSE_CLAUSES[config.pose_mode]} Compact, solid, "
            f"print-friendly geometry with firmly grounded footwear. {lower_clause}"
        ),
        (
            "Background and lighting: flat #808080 mid-gray solid background, completely "
            "even neutral studio lighting with zero cast shadows, zero props, zero text, "
            "zero labels, zero grid lines, and zero borders."
        ),
    ]

    if config.extra_notes:
        parts.append(f"Additional details: {config.extra_notes}.")

    return "\n\n".join(parts)


def build_reference_checklist(config: FigurinePromptConfig) -> tuple[str, ...]:
    """Return a concise verification checklist matching the selected prompt settings."""
    if not isinstance(config, FigurinePromptConfig):
        raise ProValidationError("config must be a FigurinePromptConfig instance.")

    items = [
        "Confirm flat #808080 mid-gray background with no cast shadows, text, or borders.",
        "Verify true-to-life proportions (not chibi), faithful face/hair likeness, and solid hair volumes.",
        "Check that footwear is grounded and geometry is compact with no fragile thin overhangs.",
    ]
    if config.view_mode is FigurineViewMode.TURNAROUND_2X2:
        items.insert(
            0,
            "Confirm all 4 orthographic views (front, 90° left, 90° right, back) align horizontally at head, shoulders, waist, knees, and feet.",
        )
    else:
        items.insert(
            0,
            "Confirm single full-body orthographic front view fills ~85% of frame height cleanly.",
        )
    return tuple(items)


__all__ = [
    "ALLOWED_FIGURINE_FILENAMES",
    "ALLOWED_FIGURINE_INPUT_EXTENSIONS",
    "BASE_DIAMETER_MAX_MM",
    "BASE_DIAMETER_MIN_MM",
    "BASE_THICKNESS_MAX_MM",
    "BASE_THICKNESS_MIN_MM",
    "EXTRA_NOTES_MAX_LEN",
    "FigurineBaseMode",
    "FigurineDimensionsMm",
    "FigurineMetrics",
    "FigurinePoseMode",
    "FigurinePrintConfig",
    "FigurinePromptConfig",
    "FigurineStyle",
    "FigurineSubjectScope",
    "FigurineViewMode",
    "HEIGHT_MAX_MM",
    "HEIGHT_MIN_MM",
    "PRINTER_PROFILE_DEFAULTS",
    "PrinterProfile",
    "PrinterProfileDefaults",
    "RELIEF_MAX",
    "RELIEF_MIN",
    "build_reference_checklist",
    "build_reference_prompt",
]
