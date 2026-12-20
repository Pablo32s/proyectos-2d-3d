"""2x2 turnaround prompt templates injected with per-entity poses (GAME_READY_SPEC §4)."""

from __future__ import annotations

from dataclasses import dataclass

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.game_presets import EntityType

DEFAULT_STYLE = "stylized game-ready PBR"
MAX_DESCRIPTION_CHARS = 1000
MAX_STYLE_CHARS = 200

TURNAROUND_PROMPT_TEMPLATE = (
    "Create a clean 2x2 orthographic turnaround sheet for 3D game asset generation "
    "(front view top-left, back view top-right, left profile bottom-left, right profile bottom-right) "
    "of a {entity_type}: {description}.\n"
    "\n"
    "Strict requirements:\n"
    "- Pose: {pose_from_entity_type}.\n"
    "- Style: {style} (clean geometry, readable silhouettes, game-ready proportions).\n"
    "- Lighting: completely flat, even, diffused studio lighting with NO harsh shadows, NO rim lighting, and NO ambient occlusion baked onto the surface.\n"
    "- Background: solid uniform mid-gray (#808080) with zero floor shadows or gradients.\n"
    "- Camera: true orthographic projection (zero perspective distortion), eye-level elevation, identical vertical height and horizontal alignment across all four views.\n"
    "- Consistency: exact same proportions, colors, and details across all 4 angles. No text, no watermarks, no grid lines."
)


@dataclass(frozen=True)
class TurnaroundPromptSpec:
    """Immutable prompt request: entity type drives the injected pose clause."""

    entity_type: EntityType
    description: str
    style: str = DEFAULT_STYLE

    def __post_init__(self) -> None:
        if not isinstance(self.entity_type, EntityType):
            raise ProValidationError("entity_type must be an EntityType.")
        if not isinstance(self.description, str) or not self.description.strip():
            raise ProValidationError("description must be a non-empty string.")
        description = self.description.strip()
        if len(description) > MAX_DESCRIPTION_CHARS:
            raise ProValidationError(
                f"description must be at most {MAX_DESCRIPTION_CHARS} characters."
            )
        if not isinstance(self.style, str) or not self.style.strip():
            raise ProValidationError("style must be a non-empty string.")
        style = self.style.strip()
        if len(style) > MAX_STYLE_CHARS:
            raise ProValidationError(f"style must be at most {MAX_STYLE_CHARS} characters.")
        object.__setattr__(self, "description", description)
        object.__setattr__(self, "style", style)

    def render(self) -> str:
        """Render the exact GAME_READY_SPEC §4 turnaround prompt."""
        return TURNAROUND_PROMPT_TEMPLATE.format(
            entity_type=self.entity_type.prompt_noun,
            description=self.description,
            pose_from_entity_type=self.entity_type.pose_clause,
            style=self.style,
        )
