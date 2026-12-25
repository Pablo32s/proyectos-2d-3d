"""Basic HTTP contract tests for the Pro FastAPI surface (`pro_studio/api`)."""

from __future__ import annotations

import io
import logging
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from pro_studio.api.app_factory import create_pro_app
from pro_studio.api.pro_routes import create_pro_router
from pro_studio.application.dtos import GameCreatureResponseDTO
from pro_studio.application.use_cases.generate_prompt import (
    GeneratePromptUseCase,
    GenerateTurnaroundSheetUseCase,
)
from pro_studio.domain.errors import (
    ProBlenderError,
    ProEngineUnavailableError,
    ProValidationError,
)


class _UnconfiguredGemini:
    is_configured = False


class _StaticProgress:
    def snapshot(self) -> dict:
        return {
            "active": False,
            "stage": "idle",
            "percent": 0.0,
            "stage_percent": 0.0,
            "detail": "",
            "elapsed_seconds": 0.0,
        }


class _FakeCreatureUseCase:
    def __init__(self, *, result=None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.commands = []

    def execute(self, cmd):
        self.commands.append(cmd)
        if self.error is not None:
            raise self.error
        return self.result


def _png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), (128, 128, 128)).save(buffer, format="PNG")
    return buffer.getvalue()


def _creature_dto() -> GameCreatureResponseDTO:
    return GameCreatureResponseDTO(
        id="asset-1",
        entity_type="prop",
        target_engine="unity",
        format="glb",
        filename="asset-1.glb",
        download_url="/pro-outputs/asset-1/asset-1.glb",
        low_poly_url="/pro-outputs/asset-1/low_poly.glb",
        albedo_url="/pro-outputs/asset-1/albedo.png",
        normal_url="/pro-outputs/asset-1/normal.png",
        ao_url="/pro-outputs/asset-1/ao.png",
        fbx_url="/pro-outputs/asset-1/asset-1.fbx",
        texture_source="blender_4view",
        roughness=0.45,
        height_m=0.5,
        high_poly_faces=120000,
        low_poly_faces=1800,
        quad_count=1800,
        tri_count=3600,
        triangle_equivalent=3600,
        max_triangles=4000,
        within_triangle_budget=True,
        quad_ratio=1.0,
        is_watertight=True,
        is_manifold=True,
        seconds=12.5,
        topology={"boundary_edges": 0},
    )


class ProAppRoutesTests(unittest.TestCase):
    """Exercises the composed Pro app (Free submodule mounted read-only + Pro routes)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        root = Path(cls._tmp.name)
        cls.pro_output = root / "pro"
        cls.free_output = root / "free"
        cls.app = create_pro_app(
            pro_output_dir=cls.pro_output,
            free_output_dir=cls.free_output,
            log_path=root / "pro.log",
            gemini_client=_UnconfiguredGemini(),
        )
        cls.client = TestClient(cls.app)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_health_reports_pro_status(self) -> None:
        response = self.client.get("/api/pro/health")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ok")
        self.assertTrue(body["pro_ready"])
        self.assertTrue(body["free_submodule_ready"])
        self.assertIsInstance(body["blender_ready"], bool)
        self.assertIsInstance(body["cpp_retopo_ready"], bool)
        self.assertFalse(body["gemini_configured"])
        self.assertEqual(body["pro_output_dir"], str(self.pro_output.resolve()))
        self.assertEqual(body["free_output_dir"], str(self.free_output.resolve()))

    def test_presets_exposes_spec_catalog(self) -> None:
        response = self.client.get("/api/pro/presets")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        entity_types = {item["entity_type"] for item in body["entity_types"]}
        self.assertEqual(entity_types, {"creature", "animal", "prop"})
        self.assertEqual(
            set(body["target_engines"]),
            {"universal_glb", "godot", "unity", "unreal"},
        )
        self.assertEqual(body["default_target_engine"], "universal_glb")
        self.assertEqual(set(body["fbx_target_engines"]), {"unity", "unreal"})
        self.assertEqual(body["roughness_styles"], {"stylized": 0.55, "plastic_leather": 0.45})
        self.assertEqual(set(body["texture_sources"]), {"blender_4view", "hunyuan_paint"})
        self.assertIn(448, body["allowed_resolutions"])
        self.assertEqual(body["default_resolution"], 448)

    def test_progress_returns_snapshot(self) -> None:
        response = self.client.get("/api/pro/progress")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        for key in ("active", "stage", "percent", "stage_percent", "detail", "elapsed_seconds"):
            self.assertIn(key, body)

    def test_generate_prompt_offline_template(self) -> None:
        response = self.client.post(
            "/api/pro/generate-prompt",
            json={"entity_type": "creature", "description": "forest goblin", "style": "stylized"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["source"], "template")
        self.assertEqual(body["entity_type"], "creature")
        self.assertIn("forest goblin", body["prompt"])
        self.assertIn(body["pose"], body["prompt"])

    def test_generate_prompt_rejects_invalid_entity(self) -> None:
        response = self.client.post(
            "/api/pro/generate-prompt",
            json={"entity_type": "robot", "description": "x"},
        )
        self.assertEqual(response.status_code, 400)

    def test_generate_prompt_enhance_without_gemini_is_503(self) -> None:
        response = self.client.post(
            "/api/pro/generate-prompt",
            json={"entity_type": "prop", "description": "wooden crate", "enhance": True},
        )
        self.assertEqual(response.status_code, 503)

    def test_generate_turnaround_without_gemini_is_503(self) -> None:
        response = self.client.post(
            "/api/pro/generate-turnaround",
            json={"entity_type": "animal", "description": "tree frog"},
        )
        self.assertEqual(response.status_code, 503)

    def test_generate_turnaround_rejects_invalid_entity(self) -> None:
        response = self.client.post(
            "/api/pro/generate-turnaround",
            json={"entity_type": "vehicle", "description": "x"},
        )
        self.assertEqual(response.status_code, 400)

    def test_game_humanoid_is_wired_and_validates_payload(self) -> None:
        missing_body = self.client.post("/api/pro/game-humanoid")
        self.assertEqual(missing_body.status_code, 422)

        bad_outfit = self.client.post(
            "/api/pro/game-humanoid",
            json={"outfit_preset": "nonexistent_pack", "height_m": 1.75},
        )
        self.assertEqual(bad_outfit.status_code, 400)

        bad_hex = self.client.post(
            "/api/pro/game-humanoid",
            json={"primary_hex": "not-a-color"},
        )
        self.assertEqual(bad_hex.status_code, 400)

    def test_game_creature_requires_file(self) -> None:
        response = self.client.post("/api/pro/game-creature", data={"entity_type": "prop"})
        self.assertEqual(response.status_code, 422)

    def test_game_creature_rejects_corrupt_image(self) -> None:
        response = self.client.post(
            "/api/pro/game-creature",
            files={"file": ("broken.png", b"not-an-image", "image/png")},
            data={"entity_type": "creature"},
        )
        self.assertEqual(response.status_code, 400)

    def test_game_creature_rejects_invalid_entity(self) -> None:
        response = self.client.post(
            "/api/pro/game-creature",
            files={"file": ("creature.png", _png_bytes(), "image/png")},
            data={"entity_type": "robot"},
        )
        self.assertEqual(response.status_code, 400)

    def test_root_serves_pro_shell_and_free_ui_is_mounted(self) -> None:
        root = self.client.get("/")
        self.assertEqual(root.status_code, 200)
        self.assertIn("studio-3d-pro", root.text)
        self.assertIn("/pro-static/sprite.svg", root.text)

        sprite = self.client.get("/pro-static/sprite.svg")
        self.assertEqual(sprite.status_code, 200)

        free_ui = self.client.get("/free")
        self.assertEqual(free_ui.status_code, 200)
        self.assertIn("<html", free_ui.text.lower())

        free_health = self.client.get("/health")
        self.assertEqual(free_health.status_code, 200)


class ProRoutesContractTests(unittest.TestCase):
    """Exercises the `/api/pro` router directly with a stub `game_creature` use case."""

    def _client_for(self, fake_uc: _FakeCreatureUseCase) -> TestClient:
        app = FastAPI()
        app.include_router(
            create_pro_router(
                prompt_uc=GeneratePromptUseCase(),
                turnaround_uc=GenerateTurnaroundSheetUseCase(),
                creature_uc=fake_uc,
                progress=_StaticProgress(),
                logger=logging.getLogger("pro_studio.tests"),
                status_provider=lambda: {"status": "ok"},
            )
        )
        return TestClient(app)

    def test_game_creature_maps_form_fields_and_returns_dto(self) -> None:
        fake = _FakeCreatureUseCase(result=_creature_dto())
        client = self._client_for(fake)

        response = client.post(
            "/api/pro/game-creature",
            files={"file": ("crate.png", _png_bytes(), "image/png")},
            data={
                "entity_type": "prop",
                "target_engine": "unity",
                "target_quads": "1800",
                "height_m": "0.5",
                "roughness_style": "plastic_leather",
                "export_fbx": "true",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["filename"], "asset-1.glb")
        self.assertEqual(response.json()["target_engine"], "unity")
        self.assertEqual(len(fake.commands), 1)
        cmd = fake.commands[0]
        self.assertEqual(cmd.config.entity_type.value, "prop")
        self.assertEqual(cmd.config.target_engine.value, "unity")
        self.assertEqual(cmd.config.target_quads, 1800)
        self.assertEqual(cmd.config.height_m, 0.5)
        self.assertEqual(cmd.config.roughness_style.value, "plastic_leather")
        self.assertTrue(cmd.config.export_fbx)
        self.assertEqual(cmd.source_filename, "crate.png")

    def test_game_creature_maps_use_case_errors(self) -> None:
        cases = (
            (ProValidationError("bad config"), 400),
            (ProEngineUnavailableError("no gpu"), 503),
            (ProBlenderError("bake failed"), 500),
        )
        for error, expected_status in cases:
            with self.subTest(error=type(error).__name__):
                fake = _FakeCreatureUseCase(error=error)
                client = self._client_for(fake)
                response = client.post(
                    "/api/pro/game-creature",
                    files={"file": ("creature.png", _png_bytes(), "image/png")},
                    data={"entity_type": "creature"},
                )
                self.assertEqual(response.status_code, expected_status)

    def test_game_humanoid_returns_501_when_use_case_not_injected(self) -> None:
        client = self._client_for(_FakeCreatureUseCase(result=_creature_dto()))
        response = client.post("/api/pro/game-humanoid")
        self.assertEqual(response.status_code, 501)
        self.assertIn("B2", response.json()["detail"])


if __name__ == "__main__":
    unittest.main()
