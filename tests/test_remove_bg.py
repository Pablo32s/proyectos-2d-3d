"""CPU-only unit and API tests for the standalone Remove BG tool."""

from __future__ import annotations

import ast
import io
import logging
import tempfile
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
    RemoveBackgroundUseCase,
    sanitize_output_filename,
)
from pro_studio.domain.errors import ProDomainError, ProValidationError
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
        # Preserve background pixels as transparent (0), inner ring as soft alpha (110), core opaque (255).
        out = np.zeros_like(arr)
        out[12:26, 20:40] = (90, 140, 210, 110)
        out[15:23, 24:36] = (90, 140, 210, 255)
        return Image.fromarray(out, mode="RGBA")


def _encode_png(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


class TestRemoveBgIsolation(unittest.TestCase):
    """Ensures Remove BG modules carry zero 3D or GPU imports."""

    def test_no_3d_or_torch_imports(self) -> None:
        files = [
            _REPO_ROOT / "pro_studio" / "application" / "use_cases" / "remove_background.py",
            _REPO_ROOT / "pro_studio" / "infrastructure" / "remove_bg_repository.py",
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


class TestRemoveBgApiAndUseCase(unittest.TestCase):
    """Covers full-resolution soft-alpha removal, autocrop, errors, and static JS route."""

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
        self.assertEqual(set(body.keys()), {"asset_id", "filename", "png_url", "width", "height", "autocropped"})
        self.assertEqual(body["filename"], "hero_shot_nobg.png")
        self.assertEqual(body["width"], 60)
        self.assertEqual(body["height"], 40)
        self.assertFalse(body["autocropped"])
        self.assertEqual(body["png_url"], f"/pro-outputs/remove-bg/{body['asset_id']}/{body['filename']}")

        saved_path = self.repo.prepare_asset_dir(body["asset_id"]) / body["filename"]
        self.assertTrue(saved_path.is_file())
        with Image.open(saved_path) as out:
            self.assertEqual(out.size, (60, 40))
            self.assertEqual(out.mode, "RGBA")
            alphas = set(int(a) for a in np.unique(np.asarray(out)[..., 3]))
            self.assertEqual(alphas, {0, 110, 255})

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

        missing_resp = self.client.post("/api/pro/remove-bg", data={"autocrop": "false"})
        self.assertEqual(missing_resp.status_code, 422)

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

        static_resp = client.get("/pro-static/remove_bg.js")
        self.assertEqual(static_resp.status_code, 200)
        self.assertIn("javascript", static_resp.headers.get("content-type", "").lower())
        self.assertIn("/api/pro/remove-bg", static_resp.text)

        source = Image.new("RGBA", (32, 32), (255, 255, 255, 255))
        for y in range(10, 22):
            for x in range(10, 22):
                source.putpixel((x, y), (200, 40, 40, 255))
        with patch(
            "pro_studio.infrastructure.pixel_art.bg_remover_adapter._load_free_vision",
            side_effect=ImportError("mocked offline"),
        ):
            resp = client.post(
                "/api/pro/remove-bg",
                files={"image": ("mounted.png", _encode_png(source), "image/png")},
                data={"autocrop": "false"},
            )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["width"], 32)
        self.assertEqual(resp.json()["height"], 32)
        self.assertFalse(resp.json()["autocropped"])


if __name__ == "__main__":
    unittest.main()
