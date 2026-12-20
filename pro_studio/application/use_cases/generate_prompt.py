"""Prompt generation use cases: deterministic turnaround template + optional Gemini helpers."""

from __future__ import annotations

import base64
from typing import Optional

from pro_studio.application.dtos import (
    GeneratePromptCommand,
    GeneratePromptResponseDTO,
    GenerateTurnaroundCommand,
    GenerateTurnaroundResponseDTO,
)
from pro_studio.domain.errors import ProPromptProviderError
from pro_studio.domain.game_presets import EntityType
from pro_studio.domain.ports import PromptEnhancementPort, TurnaroundImagePort
from pro_studio.domain.prompt_templates import DEFAULT_STYLE, TurnaroundPromptSpec


def _build_spec(entity_type: str, description: str, style: Optional[str]) -> TurnaroundPromptSpec:
    resolved_style = DEFAULT_STYLE if style is None else style
    return TurnaroundPromptSpec(
        entity_type=EntityType.parse(entity_type),
        description=description,
        style=resolved_style,
    )


class GeneratePromptUseCase:
    """Builds the GAME_READY_SPEC §4 prompt with the entity pose injected; $0 template by default."""

    def __init__(self, *, prompt_enhancer: Optional[PromptEnhancementPort] = None) -> None:
        self._enhancer = prompt_enhancer

    def execute(self, cmd: GeneratePromptCommand) -> GeneratePromptResponseDTO:
        spec = _build_spec(cmd.entity_type, cmd.description, cmd.style)
        prompt = spec.render()
        source = "template"
        if cmd.enhance:
            if self._enhancer is None:
                raise ProPromptProviderError(
                    "Prompt enhancement requires a configured Gemini client (GEMINI_API_KEY)."
                )
            enhanced = self._enhancer.enhance_prompt(prompt)
            if not isinstance(enhanced, str) or not enhanced.strip():
                raise ProPromptProviderError("Gemini returned an empty prompt.")
            prompt = enhanced.strip()
            source = "gemini"
        return GeneratePromptResponseDTO(
            entity_type=spec.entity_type.value,
            prompt=prompt,
            pose=spec.entity_type.pose_clause,
            style=spec.style,
            source=source,
        )


class GenerateTurnaroundSheetUseCase:
    """Generates a 2x2 turnaround sheet through the optional Gemini image model."""

    def __init__(self, *, image_generator: Optional[TurnaroundImagePort] = None) -> None:
        self._image_generator = image_generator

    def execute(self, cmd: GenerateTurnaroundCommand) -> GenerateTurnaroundResponseDTO:
        spec = _build_spec(cmd.entity_type, cmd.description, cmd.style)
        prompt = spec.render()
        if self._image_generator is None:
            raise ProPromptProviderError(
                "Turnaround sheet generation requires a configured Gemini client (GEMINI_API_KEY)."
            )
        image_bytes = self._image_generator.generate_turnaround_image(prompt)
        if not image_bytes:
            raise ProPromptProviderError("Gemini returned no image data.")
        encoded = base64.b64encode(image_bytes).decode("ascii")
        return GenerateTurnaroundResponseDTO(
            entity_type=spec.entity_type.value,
            prompt=prompt,
            image_data_url=f"data:image/png;base64,{encoded}",
        )
