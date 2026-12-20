"""Unit tests for GAME_READY_SPEC §4 turnaround prompt templates and prompt use cases."""

from __future__ import annotations

import unittest

from pro_studio.application.dtos import (
    GeneratePromptCommand,
    GenerateTurnaroundCommand,
)
from pro_studio.application.use_cases.generate_prompt import (
    GeneratePromptUseCase,
    GenerateTurnaroundSheetUseCase,
)
from pro_studio.domain.errors import ProPromptProviderError, ProValidationError
from pro_studio.domain.game_presets import EntityType
from pro_studio.domain.prompt_templates import (
    DEFAULT_STYLE,
    TURNAROUND_PROMPT_TEMPLATE,
    TurnaroundPromptSpec,
)

SPEC_TEMPLATE = (
    "Create a clean 2x2 orthographic turnaround sheet for 3D game asset generation "
    "(front view top-left, back view top-right, left profile bottom-left, right profile bottom-right) "
    "of a {entity_type}: {description}.\n"
    "\n"
    "Strict requirements:\n"
    "- Pose: {pose_from_entity_type}.\n"
    "- Style: {style} (clean geometry, readable silhouettes, game-ready proportions).\n"
    "- Lighting: completely flat, even, diffused studio lighting with NO harsh shadows, "
    "NO rim lighting, and NO ambient occlusion baked onto the surface.\n"
    "- Background: solid uniform mid-gray (#808080) with zero floor shadows or gradients.\n"
    "- Camera: true orthographic projection (zero perspective distortion), eye-level elevation, "
    "identical vertical height and horizontal alignment across all four views.\n"
    "- Consistency: exact same proportions, colors, and details across all 4 angles. "
    "No text, no watermarks, no grid lines."
)


class TestTurnaroundPromptTemplate(unittest.TestCase):
    def test_template_matches_spec_verbatim(self):
        self.assertEqual(TURNAROUND_PROMPT_TEMPLATE, SPEC_TEMPLATE)

    def test_creature_prompt_injects_pose_and_description(self):
        spec = TurnaroundPromptSpec(
            entity_type=EntityType.CREATURE,
            description="a chunky stone golem with glowing moss",
        )
        prompt = spec.render()
        self.assertIn("of a creature: a chunky stone golem with glowing moss.", prompt)
        self.assertIn(
            "- Pose: neutral symmetrical standing pose with limbs, tail, and accessories "
            "clearly separated from the torso.",
            prompt,
        )
        self.assertIn(f"- Style: {DEFAULT_STYLE} (clean geometry", prompt)
        self.assertIn("solid uniform mid-gray (#808080)", prompt)

    def test_animal_and_prop_prompts(self):
        animal = TurnaroundPromptSpec(EntityType.ANIMAL, "a dire wolf").render()
        self.assertIn("of a animal: a dire wolf.", animal)
        self.assertIn("neutral standing quadruped pose with all four legs clearly separated", animal)
        prop = TurnaroundPromptSpec(EntityType.PROP, "a treasure chest", style="low-poly stylized").render()
        self.assertIn("of a prop: a treasure chest.", prop)
        self.assertIn("centered symmetrical neutral orientation, floating cleanly", prop)
        self.assertIn("- Style: low-poly stylized (clean geometry", prop)

    def test_invalid_prompt_inputs_rejected(self):
        with self.assertRaises(ProValidationError):
            TurnaroundPromptSpec(EntityType.PROP, "   ")
        with self.assertRaises(ProValidationError):
            TurnaroundPromptSpec(EntityType.PROP, "x" * 1001)
        with self.assertRaises(ProValidationError):
            TurnaroundPromptSpec(EntityType.PROP, "chest", style="")
        with self.assertRaises(ProValidationError):
            TurnaroundPromptSpec("prop", "chest")  # type: ignore[arg-type]


class _FakeEnhancer:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls: list[str] = []

    def enhance_prompt(self, base_prompt: str) -> str:
        self.calls.append(base_prompt)
        return self.reply


class _FakeImageGenerator:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.prompts: list[str] = []

    def generate_turnaround_image(self, prompt: str) -> bytes:
        self.prompts.append(prompt)
        return self.payload


class TestPromptUseCases(unittest.TestCase):
    def test_template_prompt_offline(self):
        dto = GeneratePromptUseCase().execute(
            GeneratePromptCommand(entity_type="criatura", description="a swamp troll")
        )
        self.assertEqual(dto.source, "template")
        self.assertEqual(dto.entity_type, "creature")
        self.assertEqual(dto.style, DEFAULT_STYLE)
        self.assertEqual(dto.pose, EntityType.CREATURE.pose_clause)
        self.assertEqual(dto.to_dict()["prompt"], dto.prompt)

    def test_enhance_requires_provider_and_uses_it(self):
        cmd = GeneratePromptCommand(
            entity_type="prop", description="a barrel", style="hand painted", enhance=True
        )
        with self.assertRaises(ProPromptProviderError):
            GeneratePromptUseCase().execute(cmd)
        enhancer = _FakeEnhancer("  refined prompt  ")
        dto = GeneratePromptUseCase(prompt_enhancer=enhancer).execute(cmd)
        self.assertEqual(dto.source, "gemini")
        self.assertEqual(dto.prompt, "refined prompt")
        self.assertEqual(len(enhancer.calls), 1)
        self.assertIn("- Style: hand painted (clean geometry", enhancer.calls[0])

    def test_enhance_rejects_empty_reply(self):
        cmd = GeneratePromptCommand(entity_type="animal", description="a fox", enhance=True)
        with self.assertRaises(ProPromptProviderError):
            GeneratePromptUseCase(prompt_enhancer=_FakeEnhancer("  ")).execute(cmd)

    def test_turnaround_sheet_requires_provider(self):
        cmd = GenerateTurnaroundCommand(entity_type="prop", description="a barrel")
        with self.assertRaises(ProPromptProviderError):
            GenerateTurnaroundSheetUseCase().execute(cmd)

    def test_turnaround_sheet_returns_png_data_url(self):
        generator = _FakeImageGenerator(b"\x89PNG-bytes")
        dto = GenerateTurnaroundSheetUseCase(image_generator=generator).execute(
            GenerateTurnaroundCommand(entity_type="prop", description="a barrel")
        )
        self.assertTrue(dto.image_data_url.startswith("data:image/png;base64,"))
        self.assertEqual(len(generator.prompts), 1)
        self.assertIn("of a prop: a barrel.", generator.prompts[0])

    def test_turnaround_sheet_rejects_empty_bytes(self):
        with self.assertRaises(ProPromptProviderError):
            GenerateTurnaroundSheetUseCase(
                image_generator=_FakeImageGenerator(b"")
            ).execute(GenerateTurnaroundCommand(entity_type="prop", description="a barrel"))


if __name__ == "__main__":
    unittest.main()
