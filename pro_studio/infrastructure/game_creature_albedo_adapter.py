"""Albedo projection adapter: invokes Free's ``setup_blender_projection.py`` strictly read-only."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

from pro_studio.domain.errors import ProBlenderError
from pro_studio.domain.game_creature import AlbedoProjectionRequest
from pro_studio.infrastructure.blender_runner import run_blender_script
from studio.infrastructure.blender.blender_adapter import (
    find_blender_binary,
    get_projection_script_path,
)


class FreeProjectionAlbedoAdapter:
    """Projects the 4 normalized views onto the low-poly UVs (ortho cameras + VisMask + EMIT bake)."""

    def __init__(
        self,
        *,
        blender_bin: Optional[str] = None,
        timeout_s: Optional[int] = None,
        runner: Optional[Callable[..., Any]] = None,
        script_path: Optional[Path] = None,
    ) -> None:
        self._blender_bin = blender_bin
        self._timeout_s = timeout_s
        self._runner = runner
        self._script_path = Path(script_path) if script_path is not None else None

    def _script(self) -> Path:
        return self._script_path if self._script_path is not None else get_projection_script_path()

    def is_available(self) -> bool:
        return bool(self._blender_bin or find_blender_binary()) and self._script().is_file()

    def project_albedo(self, request: AlbedoProjectionRequest) -> Path:
        if not request.low_poly_path.is_file():
            raise ProBlenderError("Low-poly OBJ is missing for 4-view albedo projection.")
        if not request.views_dir.is_dir():
            raise ProBlenderError("Normalized views directory is missing for albedo projection.")
        args = [
            "--obj", str(request.low_poly_path),
            "--views-dir", str(request.views_dir),
            "--prefix", request.prefix,
            "--out", str(request.out_projected_blend_path),
            "--out-albedo", str(request.out_albedo_png_path),
            "--bake-res", str(request.bake_res),
            "--chroma-boost", f"{request.chroma_boost:.2f}",
        ]
        run_blender_script(
            self._script(),
            args,
            blender_bin=self._blender_bin,
            timeout_s=self._timeout_s,
            runner=self._runner,
        )
        if not request.out_albedo_png_path.is_file():
            raise ProBlenderError("Albedo projection finished without producing the albedo PNG.")
        return request.out_albedo_png_path
