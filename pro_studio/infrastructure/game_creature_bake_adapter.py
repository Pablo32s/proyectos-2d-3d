"""PBR bake + export adapter: runs Pro's ``blender_game_creature.py`` script headless."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

from pro_studio.domain.errors import ProBlenderError
from pro_studio.domain.game_creature import PbrBakeArtifacts, PbrBakeRequest
from pro_studio.infrastructure.blender_runner import run_blender_script
from studio.infrastructure.blender.blender_adapter import find_blender_binary

GAME_CREATURE_SCRIPT_PATH: Path = Path(__file__).resolve().parent / "blender_game_creature.py"


class BlenderPbrBakeAdapter:
    """Bakes Normal/AO High-to-Low on Cycles CPU and exports universal GLB (+ optional FBX)."""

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
        return self._script_path if self._script_path is not None else GAME_CREATURE_SCRIPT_PATH

    def is_available(self) -> bool:
        return bool(self._blender_bin or find_blender_binary()) and self._script().is_file()

    def build_args(self, request: PbrBakeRequest) -> list[str]:
        """Build deterministic CLI arguments for ``blender_game_creature.py``."""
        args: list[str] = [
            "--high-poly", str(request.high_poly_path),
            "--albedo", str(request.albedo_png_path),
            "--out", str(request.out_glb_path),
            "--out-normal", str(request.out_normal_png_path),
            "--out-ao", str(request.out_ao_png_path),
            "--roughness", f"{request.roughness:.3f}",
            "--height-m", f"{request.height_m:.4f}",
            "--normal-size", str(request.pbr.normal_map_size),
            "--ao-size", str(request.pbr.ao_map_size),
            "--ao-samples", str(request.pbr.ao_samples),
            "--cage-extrusion", f"{request.pbr.cage_extrusion:.4f}",
            "--max-ray-distance", f"{request.pbr.max_ray_distance:.4f}",
        ]
        if request.projected_blend_path is not None:
            args += ["--projected-blend", str(request.projected_blend_path)]
        if request.low_poly_path is not None:
            args += ["--low-poly", str(request.low_poly_path)]
        if request.out_fbx_path is not None:
            args += ["--out-fbx", str(request.out_fbx_path)]
        return args

    def bake_and_export(self, request: PbrBakeRequest) -> PbrBakeArtifacts:
        if request.projected_blend_path is None and request.low_poly_path is None:
            raise ProBlenderError(
                "PBR bake requires either a projected .blend or a low-poly mesh."
            )
        if not request.high_poly_path.is_file():
            raise ProBlenderError("High-poly mesh is missing for the Normal/AO bake.")
        if not request.albedo_png_path.is_file():
            raise ProBlenderError("Albedo PNG is missing for the PBR material.")
        run_blender_script(
            self._script(),
            self.build_args(request),
            blender_bin=self._blender_bin,
            timeout_s=self._timeout_s,
            runner=self._runner,
        )
        for required in (
            request.out_glb_path,
            request.out_normal_png_path,
            request.out_ao_png_path,
        ):
            if not required.is_file():
                raise ProBlenderError(f"PBR bake did not produce {required.name}.")
        fbx_path: Optional[Path] = None
        if request.out_fbx_path is not None:
            if not request.out_fbx_path.is_file():
                raise ProBlenderError("FBX export was requested but not produced.")
            fbx_path = request.out_fbx_path
        return PbrBakeArtifacts(
            glb_path=request.out_glb_path,
            normal_map_path=request.out_normal_png_path,
            ao_map_path=request.out_ao_png_path,
            fbx_path=fbx_path,
        )
