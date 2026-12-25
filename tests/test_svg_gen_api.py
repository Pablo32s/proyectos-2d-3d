"""API, use-case, repository, and AST isolation tests for svg_gen Phase 3."""

from __future__ import annotations

import ast
import io
import tempfile
import unittest
import uuid
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from pro_studio.api.app_factory import create_pro_app
from pro_studio.api.svg_gen_routes import create_svg_gen_router
from pro_studio.application.use_cases.generate_svg import GenerateSvgUseCase
from pro_studio.domain.errors import ProDomainError, ProValidationError
from pro_studio.domain.svg_gen import (
    SvgGenConfig,
    SvgGenResult,
    SvgInteriorMode,
    SvgMode,
    SvgViewBoxPreset,
)
from pro_studio.infrastructure.svg_gen.svg_gen_repository import (
    FilesystemSvgGenRepository,
    sanitize_filename_stem,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_IMPORTS = {
    "torch",
    "bpy",
    "hy3dgen",
    "trimesh",
    "shapely",
    "manifold3d",
    "cv2",
    "vtracer",
    "onnxruntime",
}


class _FakeVectorizer:
    def __init__(
        self,
        *,
        result: SvgGenResult | None = None,
        error: Exception | None = None,
    ) -> None:
        self._result = result
        self._error = error
        self.calls: list[tuple[bytes, SvgGenConfig]] = []

    def vectorize(self, image_bytes: bytes, config: SvgGenConfig) -> SvgGenResult:
        self.calls.append((image_bytes, config))
        if self._error is not None:
            raise self._error
        if self._result is not None:
            return self._result
        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M2 2H22V22H2Z"/></svg>'
        colors = ("#FF0000", "#00FF00") if config.mode == SvgMode.MULTICOLOR else ()
        return SvgGenResult(
            asset_id="",
            filename="",
            svg_content=svg,
            svg_url="",
            viewbox="0 0 24 24",
            path_count=1,
            byte_size=len(svg.encode("utf-8")),
            mode=config.mode,
            detected_colors=colors,
            backend_used="fake-cpu",
            warning=None,
        )


def _make_png_bytes() -> bytes:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, 54, 54], fill=(20, 100, 220, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _build_test_app(
    tmp_dir: Path,
    vectorizer: _FakeVectorizer | None = None,
) -> tuple[FastAPI, _FakeVectorizer, FilesystemSvgGenRepository]:
    fake = vectorizer or _FakeVectorizer()
    repo = FilesystemSvgGenRepository(tmp_dir)
    uc = GenerateSvgUseCase(vectorizer=fake, repository=repo)
    app = FastAPI()
    app.include_router(create_svg_gen_router(generate_svg_uc=uc))
    return app, fake, repo


class TestSvgGenRepository(unittest.TestCase):
    def test_allocate_save_and_public_url(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = FilesystemSvgGenRepository(root)
            asset_id = repo.allocate_asset_id()
            parsed = uuid.UUID(asset_id)
            self.assertEqual(str(parsed), asset_id)

            svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"></svg>'
            saved = repo.save_svg(asset_id, "my logo @2x", svg)
            expected = (root / "svg-gen" / asset_id / "my-logo-2x.svg").resolve()
            self.assertEqual(saved, expected)
            self.assertTrue(saved.is_file())
            self.assertEqual(saved.read_text(encoding="utf-8"), svg)
            self.assertEqual(
                repo.public_url(asset_id, saved.name),
                f"/pro-outputs/svg-gen/{asset_id}/my-logo-2x.svg",
            )

    def test_path_traversal_and_invalid_identifiers_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = FilesystemSvgGenRepository(Path(tmp))
            valid_id = repo.allocate_asset_id()
            svg = "<svg/>"

            for bad_id in ("../escape", "not-a-uuid", f"{valid_id}/..", "a\\b", f"{valid_id}\x00"):
                with self.subTest(bad_id=bad_id):
                    with self.assertRaises(ProValidationError):
                        repo.save_svg(bad_id, "icon", svg)
                    with self.assertRaises(ProValidationError):
                        repo.public_url(bad_id, "icon.svg")

            for bad_stem in ("", "   ", ".", "..", "../secret", "a/b", "a\\b", "icon\x00name"):
                with self.subTest(bad_stem=bad_stem):
                    with self.assertRaises(ProValidationError):
                        repo.save_svg(valid_id, bad_stem, svg)

            for bad_file in ("", "..", "../icon.svg", "dir/icon.svg", "icon.png", "icon\x00.svg"):
                with self.subTest(bad_file=bad_file):
                    with self.assertRaises(ProValidationError):
                        repo.public_url(valid_id, bad_file)

            with self.assertRaises(ProValidationError):
                repo.save_svg(valid_id, "icon", "   ")

    def test_sanitize_filename_stem(self) -> None:
        self.assertEqual(sanitize_filename_stem("../../etc/passwd.png"), "passwd")
        self.assertEqual(sanitize_filename_stem(r"C:\fake\dir\my icon (1).webp"), "my-icon-1")
        self.assertEqual(sanitize_filename_stem("..."), "icon")
        self.assertEqual(sanitize_filename_stem(""), "icon")


class TestSvgGenRoutes(unittest.TestCase):
    def test_options_endpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app, _, _ = _build_test_app(Path(tmp))
            client = TestClient(app)
            resp = client.get("/api/pro/svg-gen/options")
            self.assertEqual(resp.status_code, 200)
            payload = resp.json()
            self.assertEqual(
                [m["value"] for m in payload["modes"]],
                ["mono_icon", "multicolor", "outline"],
            )
            self.assertEqual(
                [p["value"] for p in payload["viewbox_presets"]],
                ["original", "icon_24", "icon_32", "icon_64"],
            )
            self.assertEqual(payload["defaults"]["color_count"], "auto")
            self.assertEqual(payload["defaults"]["use_css_vars"], False)
            self.assertEqual(
                [m["value"] for m in payload["interior_modes"]],
                ["silhouette", "luma_cutout", "color_edges"],
            )
            self.assertEqual(payload["defaults"]["interior_mode"], "silhouette")
            self.assertEqual(payload["defaults"]["detail_threshold"], 0.50)
            self.assertEqual(payload["defaults"]["cutout_width_px"], 2.0)
            self.assertEqual(payload["ranges"]["detail_threshold"], [0.05, 0.95])
            self.assertEqual(payload["ranges"]["cutout_width_px"], [0.5, 12.0])
            self.assertEqual(payload["preview_backdrops"], ["checker", "light", "dark"])

    def test_generate_auto_color_count_200(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app, fake, repo = _build_test_app(root)
            client = TestClient(app)
            resp = client.post(
                "/api/pro/svg-gen/generate",
                files={"image": ("hero_icon.png", _make_png_bytes(), "image/png")},
                data={"mode": "mono_icon", "color_count": "auto", "remove_bg": "false"},
            )
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            expected_keys = {
                "asset_id",
                "filename",
                "svg_url",
                "svg_content",
                "viewbox",
                "path_count",
                "byte_size",
                "mode",
                "detected_colors",
                "backend_used",
                "warning",
            }
            self.assertEqual(set(body.keys()), expected_keys)
            self.assertEqual(body["filename"], "hero_icon.svg")
            self.assertEqual(
                body["svg_url"],
                f"/pro-outputs/svg-gen/{body['asset_id']}/hero_icon.svg",
            )
            self.assertIsNone(fake.calls[0][1].color_count)
            self.assertFalse(fake.calls[0][1].remove_bg)
            saved = repo.base_dir / body["asset_id"] / body["filename"]
            self.assertTrue(saved.is_file())

    def test_generate_explicit_color_count_and_css_vars(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app, fake, _ = _build_test_app(Path(tmp))
            client = TestClient(app)
            resp = client.post(
                "/api/pro/svg-gen/generate",
                files={"image": ("logo.png", _make_png_bytes(), "image/png")},
                data={
                    "mode": "multicolor",
                    "color_count": "4",
                    "use_css_vars": "true",
                    "viewbox_preset": "icon_32",
                    "precision": "3",
                },
            )
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertEqual(body["mode"], "multicolor")
            self.assertEqual(body["detected_colors"], ["#FF0000", "#00FF00"])
            cfg = fake.calls[0][1]
            self.assertEqual(cfg.mode, SvgMode.MULTICOLOR)
            self.assertEqual(cfg.color_count, 4)
            self.assertTrue(cfg.use_css_vars)
            self.assertEqual(cfg.viewbox_preset, SvgViewBoxPreset.ICON_32)
            self.assertEqual(cfg.precision, 3)

    def test_generate_propagates_interior_params(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app, fake, _ = _build_test_app(Path(tmp))
            client = TestClient(app)
            resp = client.post(
                "/api/pro/svg-gen/generate",
                files={"image": ("face.png", _make_png_bytes(), "image/png")},
                data={
                    "mode": "outline",
                    "interior_mode": "color_edges",
                    "detail_threshold": "0.75",
                    "cutout_width_px": "4.5",
                },
            )
            self.assertEqual(resp.status_code, 200)
            cfg = fake.calls[0][1]
            self.assertEqual(cfg.interior_mode, SvgInteriorMode.COLOR_EDGES)
            self.assertEqual(cfg.detail_threshold, 0.75)
            self.assertEqual(cfg.cutout_width_px, 4.5)

    def test_generate_400_on_invalid_interior_params(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app, _, _ = _build_test_app(Path(tmp))
            client = TestClient(app)
            invalid_cases = [
                {"interior_mode": "unknown"},
                {"detail_threshold": "0.01"},
                {"detail_threshold": "0.99"},
                {"cutout_width_px": "0.2"},
                {"cutout_width_px": "15.0"},
            ]
            for data in invalid_cases:
                with self.subTest(data=data):
                    resp = client.post(
                        "/api/pro/svg-gen/generate",
                        files={"image": ("face.png", _make_png_bytes(), "image/png")},
                        data=data,
                    )
                    self.assertEqual(resp.status_code, 400)

    def test_generate_path_traversal_upload_filename_contained(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app, _, repo = _build_test_app(root)
            client = TestClient(app)
            resp = client.post(
                "/api/pro/svg-gen/generate",
                files={"image": ("../../evil/payload.png", _make_png_bytes(), "image/png")},
            )
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertEqual(body["filename"], "payload.svg")
            self.assertNotIn("..", body["svg_url"])
            saved = (repo.base_dir / body["asset_id"] / body["filename"]).resolve()
            self.assertTrue(saved.is_file())
            saved.relative_to(repo.base_dir)

    def test_generate_400_on_empty_or_invalid_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app, _, _ = _build_test_app(Path(tmp))
            client = TestClient(app)
            empty_resp = client.post(
                "/api/pro/svg-gen/generate",
                files={"image": ("empty.png", b"", "image/png")},
            )
            self.assertEqual(empty_resp.status_code, 400)

        with tempfile.TemporaryDirectory() as tmp:
            failing = _FakeVectorizer(error=ProValidationError("Invalid or unsupported image data."))
            app, _, _ = _build_test_app(Path(tmp), vectorizer=failing)
            client = TestClient(app)
            bad_resp = client.post(
                "/api/pro/svg-gen/generate",
                files={"image": ("bad.png", b"not-an-image", "image/png")},
            )
            self.assertEqual(bad_resp.status_code, 400)

    def test_generate_422_on_missing_image_and_invalid_params(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app, _, _ = _build_test_app(Path(tmp))
            client = TestClient(app)

            missing_resp = client.post("/api/pro/svg-gen/generate")
            self.assertEqual(missing_resp.status_code, 422)

            invalid_cases = [
                {"mode": "unsupported"},
                {"viewbox_preset": "icon_128"},
                {"color_count": "abc"},
                {"color_count": "1"},
                {"color_count": "13"},
                {"threshold": "0"},
                {"precision": "5"},
            ]
            for data in invalid_cases:
                with self.subTest(data=data):
                    resp = client.post(
                        "/api/pro/svg-gen/generate",
                        files={"image": ("icon.png", _make_png_bytes(), "image/png")},
                        data=data,
                    )
                    self.assertEqual(resp.status_code, 422)

    def test_generate_500_on_domain_or_unexpected_error(self) -> None:
        for exc in (ProDomainError("Vectorizer contract error."), RuntimeError("boom")):
            with self.subTest(exc=type(exc).__name__):
                with tempfile.TemporaryDirectory() as tmp:
                    failing = _FakeVectorizer(error=exc)
                    app, _, _ = _build_test_app(Path(tmp), vectorizer=failing)
                    client = TestClient(app, raise_server_exceptions=False)
                    resp = client.post(
                        "/api/pro/svg-gen/generate",
                        files={"image": ("icon.png", _make_png_bytes(), "image/png")},
                    )
                    self.assertEqual(resp.status_code, 500)


class TestCreateProAppMount(unittest.TestCase):
    def test_svg_gen_router_mounted_and_serves_svg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = create_pro_app(
                pro_output_dir=root / "pro",
                free_output_dir=root / "free",
                log_path=root / "pro.log",
            )
            client = TestClient(app)

            opt_resp = client.get("/api/pro/svg-gen/options")
            self.assertEqual(opt_resp.status_code, 200)

            gen_resp = client.post(
                "/api/pro/svg-gen/generate",
                files={"image": ("square.png", _make_png_bytes(), "image/png")},
                data={
                    "mode": "mono_icon",
                    "remove_bg": "false",
                    "viewbox_preset": "icon_24",
                },
            )
            self.assertEqual(gen_resp.status_code, 200)
            body = gen_resp.json()
            self.assertGreater(body["path_count"], 0)
            self.assertEqual(body["viewbox"], "0 0 24 24")

            file_resp = client.get(body["svg_url"])
            self.assertEqual(file_resp.status_code, 200)
            self.assertIn("<svg", file_resp.text)


class TestSvgGenPhase3AstIsolation(unittest.TestCase):
    def test_no_forbidden_imports(self) -> None:
        files_to_check = [
            REPO_ROOT / "pro_studio" / "infrastructure" / "svg_gen" / "svg_gen_repository.py",
            REPO_ROOT / "pro_studio" / "application" / "svg_gen_dtos.py",
            REPO_ROOT / "pro_studio" / "application" / "use_cases" / "generate_svg.py",
            REPO_ROOT / "pro_studio" / "api" / "svg_gen_routes.py",
            REPO_ROOT / "pro_studio" / "api" / "app_factory.py",
            Path(__file__).resolve(),
        ]
        for path in files_to_check:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertNotIn(top, FORBIDDEN_IMPORTS, f"{path}: forbidden import {alias.name}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".")[0]
                    self.assertNotIn(top, FORBIDDEN_IMPORTS, f"{path}: forbidden import from {node.module}")


if __name__ == "__main__":
    unittest.main()
