"""Pro application composition root: mounts the read-only Free submodule app + Pro routes + Pro UI."""

from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.routing import Route

from pro_studio.infrastructure.free_bridge import (
    PRO_ROOT,
    ensure_free_submodule_on_path,
    free_submodule_dir,
)

ensure_free_submodule_on_path()

from studio.infrastructure.web.api import create_app as create_free_app  # noqa: E402

from pro_studio.api.humanoid_routes import create_humanoid_router  # noqa: E402
from pro_studio.api.pro_routes import create_pro_router  # noqa: E402
from pro_studio.api.pixel_art_routes import create_pixel_art_router  # noqa: E402
from pro_studio.api.remove_bg_routes import create_remove_bg_router  # noqa: E402
from pro_studio.application.use_cases.generate_game_creature import GameCreatureUseCase  # noqa: E402
from pro_studio.application.use_cases.generate_humanoid import (  # noqa: E402
    GenerateHumanoidUseCase,
)
from pro_studio.application.use_cases.generate_prompt import (  # noqa: E402
    GeneratePromptUseCase,
    GenerateTurnaroundSheetUseCase,
)
from pro_studio.application.use_cases.process_pixel_art import (  # noqa: E402
    ProcessPixelArtUseCase,
)
from pro_studio.application.use_cases.remove_background import (  # noqa: E402
    RemoveBackgroundUseCase,
)
from pro_studio.infrastructure.free_adapters import (  # noqa: E402
    FreeHunyuanPaintAdapter,
    FreeHunyuanShapeAdapter,
    FreeMultiViewPreparationAdapter,
    FreeQuadRetopologyAdapter,
)
from pro_studio.infrastructure.free_ui import render_free_ui_html  # noqa: E402
from pro_studio.infrastructure.game_creature_albedo_adapter import (  # noqa: E402
    FreeProjectionAlbedoAdapter,
)
from pro_studio.infrastructure.game_creature_bake_adapter import BlenderPbrBakeAdapter  # noqa: E402
from pro_studio.infrastructure.game_creature_repository import FilesystemGameAssetRepository  # noqa: E402
from pro_studio.infrastructure.gemini_client import GeminiClient  # noqa: E402
from pro_studio.infrastructure.humanoid_repository import FilesystemHumanoidRepository  # noqa: E402
from pro_studio.infrastructure.logging_config import configure_pro_logger  # noqa: E402
from pro_studio.infrastructure.mpfb2_blender_adapter import Mpfb2BlenderAdapter  # noqa: E402
from pro_studio.domain.pixel_art_ports import (  # noqa: E402
    DEFAULT_REMBG_MODEL,
    PIXEL_ART_REMBG_MODEL,
)
from pro_studio.infrastructure.pixel_art.bg_remover_adapter import (  # noqa: E402
    FreeForegroundRemoverAdapter,
)
from pro_studio.infrastructure.pixel_art.pixel_art_repository import (  # noqa: E402
    FilesystemPixelArtRepository,
)
from pro_studio.infrastructure.pixel_art.pixel_cleaner import PixelCleaner  # noqa: E402
from pro_studio.infrastructure.pixel_art.procedural_animator import (  # noqa: E402
    ProceduralAnimator,
)
from pro_studio.infrastructure.pixel_art.spritesheet_packer import (  # noqa: E402
    SpriteSheetPacker,
)
from pro_studio.infrastructure.remove_bg_repository import (  # noqa: E402
    FilesystemRemoveBgRepository,
)
from studio.infrastructure.progress import ProgressTracker  # noqa: E402

UI_DIR: Path = (Path(__file__).resolve().parents[1] / "ui").resolve()
DEFAULT_PRO_OUTPUT_DIR: Path = PRO_ROOT / "outputs" / "pro"
DEFAULT_FREE_OUTPUT_DIR: Path = PRO_ROOT / "outputs" / "free"
DEFAULT_PRO_LOG_PATH: Path = PRO_ROOT / "outputs" / "pro_studio.log"
_NO_CACHE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0",
}
_STATIC_ASSET_REF_RE = re.compile(r'(/pro-static/[A-Za-z0-9._/-]+)(?=[#"\'])')


def _compute_ui_cache_version(ui_dir: Path) -> str:
    """Build a fresh version token from startup PRO_CACHE_BUST and latest UI file mtime."""
    boot = os.environ.get("PRO_CACHE_BUST", "").strip()
    latest_mtime_ns = 0
    if ui_dir.is_dir():
        for entry in ui_dir.iterdir():
            if entry.is_file():
                try:
                    latest_mtime_ns = max(latest_mtime_ns, entry.stat().st_mtime_ns)
                except OSError:
                    continue
    if boot:
        return f"{boot}-{latest_mtime_ns}" if latest_mtime_ns else boot
    return str(latest_mtime_ns or int(time.time() * 1000))


def _inject_asset_version(html: str, version: str) -> str:
    """Append ?v=<version> to local /pro-static/* URLs while preserving #fragment anchors."""
    return _STATIC_ASSET_REF_RE.sub(lambda m: f"{m.group(1)}?v={version}", html)


def _should_disable_cache(path: str) -> bool:
    return (
        path in ("/", "/free")
        or path.startswith("/pro-static/")
        or path.startswith("/api/pro/")
    )


def create_pro_app(
    *,
    pro_output_dir: Optional[Path] = None,
    free_output_dir: Optional[Path] = None,
    log_path: Optional[Path] = None,
    gemini_client: Optional[GeminiClient] = None,
) -> FastAPI:
    """Compose the Pro FastAPI app on top of the read-only Free submodule app (same origin)."""
    resolved_pro_output = Path(
        pro_output_dir or os.environ.get("PRO_OUTPUT_DIR", DEFAULT_PRO_OUTPUT_DIR)
    ).resolve()
    resolved_free_output = Path(
        free_output_dir or os.environ.get("FREE_OUTPUT_DIR", DEFAULT_FREE_OUTPUT_DIR)
    ).resolve()
    resolved_pro_output.mkdir(parents=True, exist_ok=True)
    resolved_free_output.mkdir(parents=True, exist_ok=True)
    resolved_log = Path(log_path or os.environ.get("PRO_LOG_FILE", DEFAULT_PRO_LOG_PATH)).resolve()
    resolved_log.parent.mkdir(parents=True, exist_ok=True)
    pro_logger = configure_pro_logger(resolved_log)

    # Free owns /health, /api/*, /static and /outputs; its outputs/logs are redirected to
    # Pro-owned folders so nothing is ever written inside the read-only submodule checkout.
    app = create_free_app(
        output_dir=resolved_free_output,
        log_path=resolved_free_output / "free_studio.log",
    )
    app.title = "studio-3d-pro"
    # Free registers "/" for its own UI: drop that route so the Pro shell owns the root
    # and the Free UI is served from "/free" (same origin, absolute URLs keep working).
    app.router.routes = [
        route
        for route in app.router.routes
        if not (
            isinstance(route, Route)
            and getattr(route, "path", None) == "/"
            and "GET" in (getattr(route, "methods", None) or set())
        )
    ]

    gpu_lock = threading.Lock()
    progress = ProgressTracker()
    repository = FilesystemGameAssetRepository(resolved_pro_output)
    albedo_projector = FreeProjectionAlbedoAdapter()
    pbr_baker = BlenderPbrBakeAdapter()
    retopologizer = FreeQuadRetopologyAdapter()
    views_adapter = FreeMultiViewPreparationAdapter()

    def _shape_generator_provider() -> FreeHunyuanShapeAdapter:
        from studio.infrastructure.hunyuan.engine_adapter import HunyuanEngine

        return FreeHunyuanShapeAdapter(HunyuanEngine(variant="mv", preload=False))

    from studio.infrastructure.hunyuan.paint_adapter import HunyuanPaintAdapter

    creature_uc = GameCreatureUseCase(
        views=views_adapter,
        shape_generator_provider=_shape_generator_provider,
        retopologizer=retopologizer,
        albedo_projector=albedo_projector,
        pbr_baker=pbr_baker,
        repository=repository,
        texture_painter=FreeHunyuanPaintAdapter(HunyuanPaintAdapter()),
        progress=progress,
        gpu_lock=gpu_lock,
    )

    gemini = gemini_client if gemini_client is not None else GeminiClient()
    prompt_uc = GeneratePromptUseCase(
        prompt_enhancer=gemini if gemini.is_configured else None
    )
    turnaround_uc = GenerateTurnaroundSheetUseCase(
        image_generator=gemini if gemini.is_configured else None
    )

    rembg_session_cache: dict[str, Any] = {}
    rembg_session_lock = threading.Lock()
    pixel_art_bg_remover = FreeForegroundRemoverAdapter(
        default_model=PIXEL_ART_REMBG_MODEL,
        session_cache=rembg_session_cache,
        session_lock=rembg_session_lock,
    )
    remove_bg_remover = FreeForegroundRemoverAdapter(
        default_model=DEFAULT_REMBG_MODEL,
        session_cache=rembg_session_cache,
        session_lock=rembg_session_lock,
    )
    pixel_art_uc = ProcessPixelArtUseCase(
        background_remover=pixel_art_bg_remover,
        cleaner=PixelCleaner(),
        animator=ProceduralAnimator(),
        packer=SpriteSheetPacker(),
        repository=FilesystemPixelArtRepository(resolved_pro_output),
        progress=progress,
    )
    remove_bg_uc = RemoveBackgroundUseCase(
        background_remover=remove_bg_remover,
        repository=FilesystemRemoveBgRepository(resolved_pro_output),
    )
    humanoid_uc = GenerateHumanoidUseCase(
        generator=Mpfb2BlenderAdapter(),
        repository=FilesystemHumanoidRepository(resolved_pro_output),
    )

    def _status_provider() -> dict[str, Any]:
        return {
            "status": "ok",
            "pro_ready": True,
            "free_submodule_ready": free_submodule_dir().is_dir(),
            "blender_ready": bool(
                albedo_projector.is_available() and pbr_baker.is_available()
            ),
            "cpp_retopo_ready": bool(retopologizer.is_ready()),
            "pixel_art_ready": True,
            "gemini_configured": bool(gemini.is_configured),
            "free_output_dir": str(resolved_free_output),
            "pro_output_dir": str(resolved_pro_output),
            "log_file": str(resolved_log),
        }

    app.include_router(
        create_pro_router(
            prompt_uc=prompt_uc,
            turnaround_uc=turnaround_uc,
            creature_uc=creature_uc,
            progress=progress,
            logger=pro_logger,
            status_provider=_status_provider,
        )
    )
    app.include_router(
        create_pixel_art_router(
            pixel_art_uc=pixel_art_uc,
            logger=pro_logger,
        )
    )
    app.include_router(
        create_remove_bg_router(
            remove_bg_uc=remove_bg_uc,
            logger=pro_logger,
        )
    )
    app.include_router(
        create_humanoid_router(
            humanoid_uc=humanoid_uc,
            logger=pro_logger,
        )
    )

    if UI_DIR.is_dir():
        app.mount("/pro-static", StaticFiles(directory=str(UI_DIR)), name="pro-static")
    app.mount("/pro-outputs", StaticFiles(directory=str(resolved_pro_output)), name="pro-outputs")

    @app.middleware("http")
    async def _disable_browser_cache(request: Request, call_next):
        response = await call_next(request)
        if _should_disable_cache(request.url.path):
            for header, value in _NO_CACHE_HEADERS.items():
                response.headers[header] = value
        return response

    @app.get("/", response_class=HTMLResponse)
    def pro_index():
        html = (UI_DIR / "pro_index.html").read_text(encoding="utf-8")
        return _inject_asset_version(html, _compute_ui_cache_version(UI_DIR))

    @app.get("/free", response_class=HTMLResponse)
    def free_ui():
        return render_free_ui_html(resolved_free_output)

    pro_logger.info(
        "studio-3d-pro ready (pro_outputs=%s, free_outputs=%s, blender=%s, cpp_retopo=%s)",
        resolved_pro_output, resolved_free_output,
        albedo_projector.is_available() and pbr_baker.is_available(),
        retopologizer.is_ready(),
    )
    return app
