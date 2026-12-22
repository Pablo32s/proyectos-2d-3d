"""CPU-only unit and API tests for the standalone Remove BG tool and rembg adapter."""

from __future__ import annotations

import ast
import io
import logging
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from pro_studio.api.app_factory import create_pro_app
from pro_studio.api.remove_bg_routes import create_remove_bg_router
from pro_studio.application.use_cases.remove_background import (
    RemoveBackgroundCommand,
    RemoveBackgroundUseCase,
    sanitize_output_filename,
)
from pro_studio.domain.errors import ProDomainError, ProValidationError
from pro_studio.domain.pixel_art_ports import (
    DEFAULT_REMBG_MODEL,
    PIXEL_ART_REMBG_MODEL,
    SUPPORTED_REMBG_MODELS,
    BackgroundRemovalPort,
)
from pro_studio.infrastructure.pixel_art.bg_remover_adapter import (
    FreeForegroundRemoverAdapter,
)
from pro_studio.infrastructure.remove_bg_repository import FilesystemRemoveBgRepository

_FORBIDDEN_IMPORTS = {"hy3dgen", "hunyuan3d", "bpy", "trimesh", "torch", "blender"}
_REPO_ROOT = Path(__file__).resolve().parent.parent


class _UnconfiguredGemini:
    is_configured = False


class _SoftAlphaFakeRemover:
    """Fake BackgroundRemovalPort that preserves resolution and emits soft alpha edges."""

    def __init__(self, output_image: Image.Image | None = None) -> None:
        self._output_image = output_image
        self.calls = 0

    def remove_background(self, image: Image.Image) -> Image.Image:
        self.calls += 1
        if self._output_image is not None:
            return self._output_image.copy()
        arr = np.asarray(image.convert("RGBA"), dtype=np.uint8).copy()
        out = np.zeros_like(arr)
        out[12:26, 20:40] = (90, 140, 210, 110)
        out[15:23, 24:36] = (90, 140, 210, 255)
        return Image.fromarray(out, mode="RGBA")


class _FakeRembgModule:
    """In-memory fake for ``rembg`` (tracks session creation and remove kwargs)."""

    def __init__(self, *, fail_alpha_matting: Exception | None = None) -> None:
        self.fail_alpha_matting = fail_alpha_matting
        self.created_sessions: list[str] = []
        self.remove_calls: list[dict[str, object]] = []

    def new_session(self, model_name: str):
        self.created_sessions.append(model_name)
        return {"model": model_name, "id": len(self.created_sessions)}

    def remove(self, image: Image.Image, **kwargs):
        self.remove_calls.append(dict(kwargs))
        if kwargs.get("alpha_matting") and self.fail_alpha_matting is not None:
            raise self.fail_alpha_matting
        arr = np.asarray(image.convert("RGBA"), dtype=np.uint8).copy()
        out = np.zeros_like(arr)
        h, w, _ = arr.shape
        out[h // 4 : h - h // 4, w // 4 : w - w // 4] = (235, 240, 245, 200 if kwargs.get("alpha_matting") else 255)
        return Image.fromarray(out, mode="RGBA")


def _encode_png(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


class TestRemoveBgIsolation(unittest.TestCase):
    """Ensures Remove BG and rembg adapter modules carry zero 3D or GPU imports."""

    def test_no_3d_or_torch_imports(self) -> None:
        files = [
            _REPO_ROOT / "pro_studio" / "domain" / "pixel_art_ports.py",
            _REPO_ROOT / "pro_studio" / "application" / "use_cases" / "remove_background.py",
            _REPO_ROOT / "pro_studio" / "infrastructure" / "remove_bg_repository.py",
            _REPO_ROOT / "pro_studio" / "infrastructure" / "pixel_art" / "bg_remover_adapter.py",
            _REPO_ROOT / "pro_studio" / "api" / "remove_bg_routes.py",
        ]
        for file_path in files:
            tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        root = alias.name.split(".", 1)[0].lower()
                        self.assertNotIn(root, _FORBIDDEN_IMPORTS, f"Forbidden import {alias.name} in {file_path}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    root = node.module.split(".", 1)[0].lower()
                    self.assertNotIn(root, _FORBIDDEN_IMPORTS, f"Forbidden import {node.module} in {file_path}")


class TestRembgAdapterBehavior(unittest.TestCase):
    """Tests cached rembg sessions, model selection, alpha matting retry, and explicit fallback."""

    def _white_on_light_wall(self) -> Image.Image:
        img = Image.new("RGBA", (32, 32), (238, 238, 235, 255))
        for y in range(8, 24):
            for x in range(8, 24):
                img.putpixel((x, y), (250, 250, 250, 255))
        return img

    def test_session_cache_reuses_models_and_supports_shared_cache(self) -> None:
        fake_rembg = _FakeRembgModule()
        cache: dict[str, object] = {}
        lock = threading.Lock()
        remove_bg_adapter = FreeForegroundRemoverAdapter(
            default_model=DEFAULT_REMBG_MODEL,
            session_cache=cache,
            session_lock=lock,
        )
        pixel_art_adapter = FreeForegroundRemoverAdapter(
            default_model=PIXEL_ART_REMBG_MODEL,
            session_cache=cache,
            session_lock=lock,
        )
        self.assertIsInstance(remove_bg_adapter, BackgroundRemovalPort)
        img = self._white_on_light_wall()

        with patch(
            "pro_studio.infrastructure.pixel_art.bg_remover_adapter._load_rembg",
            return_value=fake_rembg,
        ):
            r1 = remove_bg_adapter.remove_background_with_meta(img, model="birefnet-general")
            r2 = remove_bg_adapter.remove_background_with_meta(img, model="birefnet-general")
            r3 = remove_bg_adapter.remove_background_with_meta(img, model="isnet-general-use")
            # Pixel Art uses default isnet-general-use -> reuses cached session!
            pa_img = pixel_art_adapter.remove_background(img)
            r4 = remove_bg_adapter.remove_background_with_meta(img, model="u2net")

        self.assertEqual(fake_rembg.created_sessions, ["birefnet-general", "isnet-general-use", "u2net"])
        self.assertEqual(r1.backend_used, "rembg:birefnet-general")
        self.assertEqual(r2.backend_used, "rembg:birefnet-general")
        self.assertEqual(r3.backend_used, "rembg:isnet-general-use")
        self.assertEqual(r4.backend_used, "rembg:u2net")
        self.assertIsNone(r1.warning)
        self.assertEqual(pa_img.size, (32, 32))
        self.assertEqual(len(fake_rembg.remove_calls), 5)

    def test_alpha_matting_parameters_and_safe_retry(self) -> None:
        img = self._white_on_light_wall()
        fake_ok = _FakeRembgModule()
        adapter = FreeForegroundRemoverAdapter()
        with patch(
            "pro_studio.infrastructure.pixel_art.bg_remover_adapter._load_rembg",
            return_value=fake_ok,
        ):
            ok = adapter.remove_background_with_meta(
                img,
                model="birefnet-general",
                alpha_matting=True,
            )

        self.assertEqual(ok.backend_used, "rembg:birefnet-general")
        self.assertTrue(ok.alpha_matting)
        self.assertIsNone(ok.warning)
        call = fake_ok.remove_calls[0]
        self.assertTrue(call["alpha_matting"])
        self.assertEqual(call["alpha_matting_foreground_threshold"], 240)
        self.assertEqual(call["alpha_matting_background_threshold"], 10)
        self.assertEqual(call["alpha_matting_erode_size"], 10)

        # Simulate pymatting failing on a tiny/low-contrast image.
        fake_fail = _FakeRembgModule(fail_alpha_matting=ValueError("pymatting singular matrix"))
        adapter_retry = FreeForegroundRemoverAdapter()
        with patch(
            "pro_studio.infrastructure.pixel_art.bg_remover_adapter._load_rembg",
            return_value=fake_fail,
        ):
            retried = adapter_retry.remove_background_with_meta(
                img,
                model="u2net",
                alpha_matting=True,
            )

        self.assertEqual(retried.backend_used, "rembg:u2net")
        self.assertFalse(retried.alpha_matting)
        self.assertIsNotNone(retried.warning)
        self.assertIn("Alpha matting failed", retried.warning or "")
        self.assertEqual(len(fake_fail.remove_calls), 2)
        self.assertTrue(fake_fail.remove_calls[0]["alpha_matting"])
        self.assertFalse(fake_fail.remove_calls[1]["alpha_matting"])

    def test_rembg_unavailable_reports_explicit_fallback_warning(self) -> None:
        img = Image.new("RGBA", (32, 32), (255, 255, 255, 255))
        for y in range(10, 22):
            for x in range(10, 22):
                img.putpixel((x, y), (200, 40, 40, 255))
        adapter = FreeForegroundRemoverAdapter()
        with patch(
            "pro_studio.infrastructure.pixel_art.bg_remover_adapter._load_rembg",
            side_effect=RuntimeError("network offline"),
        ):
            outcome = adapter.remove_background_with_meta(img, model="birefnet-general")

        self.assertEqual(outcome.backend_used, "fallback:border_color")
        self.assertEqual(outcome.model, "birefnet-general")
        self.assertFalse(outcome.alpha_matting)
        self.assertIsNotNone(outcome.warning)
        self.assertIn("birefnet-general", outcome.warning or "")
        self.assertIn("network offline", outcome.warning or "")
        self.assertEqual(outcome.image.getpixel((0, 0))[3], 0)
        self.assertEqual(outcome.image.getpixel((16, 16)), (200, 40, 40, 255))

    def test_invalid_model_rejected(self) -> None:
        with self.assertRaises(ProValidationError):
            FreeForegroundRemoverAdapter(default_model="unknown-model")
        adapter = FreeForegroundRemoverAdapter()
        with self.assertRaises(ProValidationError):
            adapter.remove_background_with_meta(self._white_on_light_wall(), model="invalid")


class TestRemoveBgApiAndUseCase(unittest.TestCase):
    """Covers options, full-resolution soft-alpha removal, model/matting params, fallback warnings, and UI JS."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.pro_output = self.root / "pro"
        self.free_output = self.root / "free"
        self.remover = _SoftAlphaFakeRemover()
        self.repo = FilesystemRemoveBgRepository(self.pro_output)
        self.use_case = RemoveBackgroundUseCase(
            background_remover=self.remover,
            repository=self.repo,
        )
        self.app = FastAPI()
        self.app.include_router(create_remove_bg_router(remove_bg_uc=self.use_case))
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_options_endpoint(self) -> None:
        response = self.client.get("/api/pro/remove-bg/options")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["default_model"], DEFAULT_REMBG_MODEL)
        model_ids = [item["id"] for item in body["models"]]
        self.assertEqual(model_ids, list(SUPPORTED_REMBG_MODELS))
        self.assertEqual(body["preview_backgrounds"], ["checker", "black", "white", "green"])

    def test_remove_bg_preserves_resolution_and_soft_alpha(self) -> None:
        source = Image.new("RGBA", (60, 40), (255, 255, 255, 255))
        response = self.client.post(
            "/api/pro/remove-bg",
            files={"image": ("hero_shot.png", _encode_png(source), "image/png")},
            data={"autocrop": "false"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.remover.calls, 1)

        body = response.json()
        self.assertEqual(
            set(body.keys()),
            {
                "asset_id",
                "filename",
                "png_url",
                "width",
                "height",
                "autocropped",
                "backend_used",
                "model",
                "alpha_matting",
                "warning",
            },
        )
        self.assertEqual(body["filename"], "hero_shot_nobg.png")
        self.assertEqual(body["width"], 60)
        self.assertEqual(body["height"], 40)
        self.assertFalse(body["autocropped"])
        self.assertEqual(body["backend_used"], "custom")
        self.assertEqual(body["model"], "birefnet-general")
        self.assertFalse(body["alpha_matting"])
        self.assertIsNone(body["warning"])
        self.assertEqual(body["png_url"], f"/pro-outputs/remove-bg/{body['asset_id']}/{body['filename']}")

        saved_path = self.repo.prepare_asset_dir(body["asset_id"]) / body["filename"]
        self.assertTrue(saved_path.is_file())
        with Image.open(saved_path) as out:
            self.assertEqual(out.size, (60, 40))
            self.assertEqual(out.mode, "RGBA")
            alphas = set(int(a) for a in np.unique(np.asarray(out)[..., 3]))
            self.assertEqual(alphas, {0, 110, 255})

    def test_remove_bg_api_forwards_model_and_alpha_matting(self) -> None:
        fake_rembg = _FakeRembgModule()
        adapter = FreeForegroundRemoverAdapter()
        uc = RemoveBackgroundUseCase(background_remover=adapter, repository=self.repo)
        app = FastAPI()
        app.include_router(create_remove_bg_router(remove_bg_uc=uc))
        source = Image.new("RGBA", (40, 40), (240, 240, 240, 255))

        with patch(
            "pro_studio.infrastructure.pixel_art.bg_remover_adapter._load_rembg",
            return_value=fake_rembg,
        ):
            resp = TestClient(app).post(
                "/api/pro/remove-bg",
                files={"image": ("cat.png", _encode_png(source), "image/png")},
                data={"model": "isnet-general-use", "alpha_matting": "true", "autocrop": "false"},
            )

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["backend_used"], "rembg:isnet-general-use")
        self.assertEqual(body["model"], "isnet-general-use")
        self.assertTrue(body["alpha_matting"])
        self.assertIsNone(body["warning"])
        self.assertEqual(fake_rembg.created_sessions, ["isnet-general-use"])
        self.assertTrue(fake_rembg.remove_calls[0]["alpha_matting"])

    def test_remove_bg_autocrop_trims_transparent_margins_keeping_soft_alpha(self) -> None:
        source = Image.new("RGBA", (60, 40), (255, 255, 255, 255))
        response = self.client.post(
            "/api/pro/remove-bg",
            files={"image": ("sprite.png", _encode_png(source), "image/png")},
            data={"autocrop": "true"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["width"], 20)
        self.assertEqual(body["height"], 14)
        self.assertTrue(body["autocropped"])

        saved_path = self.repo.prepare_asset_dir(body["asset_id"]) / body["filename"]
        with Image.open(saved_path) as out:
            self.assertEqual(out.size, (20, 14))
            alphas = set(int(a) for a in np.unique(np.asarray(out)[..., 3]))
            self.assertEqual(alphas, {110, 255})

    def test_remove_bg_autocrop_empty_foreground_returns_400(self) -> None:
        empty_remover = _SoftAlphaFakeRemover(output_image=Image.new("RGBA", (20, 20), (0, 0, 0, 0)))
        uc = RemoveBackgroundUseCase(background_remover=empty_remover, repository=self.repo)
        app = FastAPI()
        app.include_router(create_remove_bg_router(remove_bg_uc=uc))
        response = TestClient(app).post(
            "/api/pro/remove-bg",
            files={"image": ("blank.png", _encode_png(Image.new("RGBA", (20, 20), (255, 255, 255, 255))), "image/png")},
            data={"autocrop": "true"},
        )
        self.assertEqual(response.status_code, 400)

    def test_remove_bg_validation_errors(self) -> None:
        valid_png = _encode_png(Image.new("RGBA", (16, 16), (120, 80, 60, 255)))
        empty_resp = self.client.post(
            "/api/pro/remove-bg",
            files={"image": ("empty.png", b"", "image/png")},
        )
        self.assertEqual(empty_resp.status_code, 400)

        corrupt_resp = self.client.post(
            "/api/pro/remove-bg",
            files={"image": ("bad.png", b"not-an-image", "image/png")},
        )
        self.assertEqual(corrupt_resp.status_code, 400)

        bad_model_resp = self.client.post(
            "/api/pro/remove-bg",
            files={"image": ("ok.png", valid_png, "image/png")},
            data={"model": "nonexistent-model"},
        )
        self.assertEqual(bad_model_resp.status_code, 400)

        missing_resp = self.client.post("/api/pro/remove-bg", data={"autocrop": "false"})
        self.assertEqual(missing_resp.status_code, 422)

        with self.assertRaises(ProValidationError):
            self.use_case.execute(
                RemoveBackgroundCommand(
                    image=Image.new("RGBA", (8, 8), (0, 0, 0, 255)),
                    alpha_matting="yes",  # type: ignore[arg-type]
                )
            )

    def test_remove_bg_error_mapping(self) -> None:
        valid_png = _encode_png(Image.new("RGBA", (16, 16), (120, 80, 60, 255)))
        silent_logger = logging.getLogger("pro_studio.remove_bg.test_silent")
        silent_logger.addHandler(logging.NullHandler())
        silent_logger.propagate = False

        class _DomainFailUseCase:
            def execute(self, cmd):
                raise ProDomainError("disk full")

        class _RuntimeFailUseCase:
            def execute(self, cmd):
                raise RuntimeError("secret stack trace")

        app_domain = FastAPI()
        app_domain.include_router(create_remove_bg_router(remove_bg_uc=_DomainFailUseCase(), logger=silent_logger))
        resp_domain = TestClient(app_domain).post(
            "/api/pro/remove-bg",
            files={"image": ("ok.png", valid_png, "image/png")},
        )
        self.assertEqual(resp_domain.status_code, 500)
        self.assertEqual(resp_domain.json()["detail"], "disk full")

        app_runtime = FastAPI()
        app_runtime.include_router(create_remove_bg_router(remove_bg_uc=_RuntimeFailUseCase(), logger=silent_logger))
        resp_runtime = TestClient(app_runtime).post(
            "/api/pro/remove-bg",
            files={"image": ("ok.png", valid_png, "image/png")},
        )
        self.assertEqual(resp_runtime.status_code, 500)
        self.assertNotIn("secret stack trace", resp_runtime.json()["detail"])

    def test_filename_sanitization_and_repository_guards(self) -> None:
        self.assertEqual(sanitize_output_filename("../../weird name!.jpg"), "weird_name_nobg.png")
        self.assertEqual(sanitize_output_filename("..."), "image_nobg.png")
        for bad_id in ("", "../etc", "not-a-uuid", "a/b"):
            with self.assertRaises(ProValidationError):
                self.repo.prepare_asset_dir(bad_id)
        asset_id = self.repo.allocate_asset_id()
        for bad_name in ("../evil.png", "sub/evil.png", "evil.jpg"):
            with self.assertRaises(ProValidationError):
                self.repo.public_url(asset_id, bad_name)

    def test_static_remove_bg_js_and_mounted_endpoint(self) -> None:
        app = create_pro_app(
            pro_output_dir=self.pro_output,
            free_output_dir=self.free_output,
            log_path=self.root / "pro.log",
            gemini_client=_UnconfiguredGemini(),
        )
        client = TestClient(app)

        options_resp = client.get("/api/pro/remove-bg/options")
        self.assertEqual(options_resp.status_code, 200)
        self.assertEqual(options_resp.json()["default_model"], "birefnet-general")

        static_resp = client.get("/pro-static/remove_bg.js")
        self.assertEqual(static_resp.status_code, 200)
        self.assertIn("javascript", static_resp.headers.get("content-type", "").lower())
        self.assertIn("/api/pro/remove-bg", static_resp.text)
        self.assertIn("/api/pro/remove-bg/options", static_resp.text)
        self.assertIn("alpha_matting", static_resp.text)
        self.assertIn("backend_used", static_resp.text)

        source = Image.new("RGBA", (32, 32), (255, 255, 255, 255))
        for y in range(10, 22):
            for x in range(10, 22):
                source.putpixel((x, y), (200, 40, 40, 255))
        with patch(
            "pro_studio.infrastructure.pixel_art.bg_remover_adapter._load_rembg",
            side_effect=ImportError("mocked offline"),
        ):
            resp = client.post(
                "/api/pro/remove-bg",
                files={"image": ("mounted.png", _encode_png(source), "image/png")},
                data={"autocrop": "false", "model": "birefnet-general", "alpha_matting": "false"},
            )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["width"], 32)
        self.assertEqual(body["height"], 32)
        self.assertFalse(body["autocropped"])
        self.assertEqual(body["backend_used"], "fallback:border_color")
        self.assertIsNotNone(body["warning"])


if __name__ == "__main__":
    unittest.main()
