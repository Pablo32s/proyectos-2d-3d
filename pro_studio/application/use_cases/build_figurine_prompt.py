"""Use case for the mandatory B3 Print Figurine 2D reference prompt builder.

Zero imports of bpy, torch, hy3dgen, or trimesh.
"""

from __future__ import annotations

from typing import Any

from pro_studio.application.figurine_dtos import (
    BuildFigurinePromptCommand,
    BuildFigurinePromptResult,
)
from pro_studio.domain.figurine import (
    EXTRA_NOTES_MAX_LEN,
    FigurinePoseMode,
    FigurinePromptConfig,
    FigurineStyle,
    FigurineSubjectScope,
    FigurineViewMode,
    build_reference_checklist,
    build_reference_prompt,
)

_VIEW_MODE_LABELS: dict[FigurineViewMode, str] = {
    FigurineViewMode.TURNAROUND_2X2: "2x2 Orthographic Turnaround (Recommended)",
    FigurineViewMode.SINGLE_FRONT: "Single Full-Body Front View",
}

_STYLE_LABELS: dict[FigurineStyle, str] = {
    FigurineStyle.RESIN_1_7: "1:7 Semi-Realistic Collectible Resin Figurine",
    FigurineStyle.ANIMATED_3D: "Semi-Realistic 3D Animated Film Sculpt",
}

_SUBJECT_SCOPE_LABELS: dict[FigurineSubjectScope, str] = {
    FigurineSubjectScope.SINGLE_SUBJECT: "Single Main Subject",
    FigurineSubjectScope.ISOLATE_LEFT: "Isolate Left Subject Only",
    FigurineSubjectScope.ISOLATE_RIGHT: "Isolate Right Subject Only",
    FigurineSubjectScope.MERGED_GROUP: "Merged Group (Single Solid Volume)",
}

_POSE_MODE_LABELS: dict[FigurinePoseMode, str] = {
    FigurinePoseMode.COMPACT_PRINT_FRIENDLY: "Compact Print-Friendly Pose",
    FigurinePoseMode.KEEP_REFERENCE_POSE: "Keep Reference Pose (Reinforced)",
}


class BuildFigurinePromptUseCase:
    """Validates prompt configuration and builds deterministic 2D reference prompts."""

    def options(self) -> dict[str, Any]:
        """Return prompt-builder choices, labels, and defaults for the UI."""
        defaults = FigurinePromptConfig()
        return {
            "view_modes": [
                {"value": mode.value, "label": _VIEW_MODE_LABELS[mode]}
                for mode in FigurineViewMode
            ],
            "styles": [
                {"value": style.value, "label": _STYLE_LABELS[style]}
                for style in FigurineStyle
            ],
            "subject_scopes": [
                {"value": scope.value, "label": _SUBJECT_SCOPE_LABELS[scope]}
                for scope in FigurineSubjectScope
            ],
            "pose_modes": [
                {"value": pose.value, "label": _POSE_MODE_LABELS[pose]}
                for pose in FigurinePoseMode
            ],
            "defaults": {
                "view_mode": defaults.view_mode.value,
                "style": defaults.style.value,
                "subject_scope": defaults.subject_scope.value,
                "pose_mode": defaults.pose_mode.value,
                "complete_cropped_lower": defaults.complete_cropped_lower,
                "extra_notes": defaults.extra_notes,
            },
            "extra_notes_max_len": EXTRA_NOTES_MAX_LEN,
        }

    def execute(self, cmd: BuildFigurinePromptCommand) -> BuildFigurinePromptResult:
        """Build the copy-ready English 2D prompt and matching verification checklist."""
        config = FigurinePromptConfig(
            view_mode=cmd.view_mode,
            style=cmd.style,
            subject_scope=cmd.subject_scope,
            pose_mode=cmd.pose_mode,
            complete_cropped_lower=cmd.complete_cropped_lower,
            extra_notes=cmd.extra_notes,
        )
        prompt = build_reference_prompt(config)
        checklist = build_reference_checklist(config)
        return BuildFigurinePromptResult(
            prompt=prompt,
            checklist=checklist,
            view_mode=config.view_mode.value,
            style=config.style.value,
            subject_scope=config.subject_scope.value,
            pose_mode=config.pose_mode.value,
            complete_cropped_lower=config.complete_cropped_lower,
            extra_notes=config.extra_notes,
        )


__all__ = ["BuildFigurinePromptUseCase"]
