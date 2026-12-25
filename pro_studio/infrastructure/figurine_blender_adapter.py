"""Subprocess adapter running the isolated headless Blender 5.2 print-figurine worker.

Zero imports of bpy, torch, hy3dgen, or trimesh.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Optional

from pro_studio.domain.errors import (
    ProBlenderError,
    ProEngineUnavailableError,
    ProValidationError,
)
from pro_studio.domain.figurine import (
    ALLOWED_FIGURINE_INPUT_EXTENSIONS,
    FigurineBaseMode,
    FigurineMetrics,
    FigurinePrintConfig,
)

DEFAULT_FIGURINE_TIMEOUT_S = 300
WORKER_SCRIPT_PATH: Path = (
    Path(__file__).resolve().parent / "blender" / "print_figurine_worker.py"
)


def _default_find_blender_binary() -> Optional[str]:
    try:
        from pro_studio.infrastructure.free_bridge import ensure_free_submodule_on_path

        ensure_free_submodule_on_path()
        from studio.infrastructure.blender.blender_adapter import find_blender_binary

        found = find_blender_binary()
        if found:
            return found
    except Exception:
        pass

    env_bin = os.environ.get("BLENDER_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    return shutil.which("blender")


def resolve_figurine_timeout_s(override: Optional[int] = None) -> int:
    if override is not None:
        return max(15, int(override))
    for env_key in ("PRO_FIGURINE_TIMEOUT_S", "PRO_BLENDER_TIMEOUT_S"):
        raw = os.environ.get(env_key, "").strip()
        if raw:
            try:
                return max(15, int(raw))
            except ValueError:
                continue
    return DEFAULT_FIGURINE_TIMEOUT_S


class FigurineBlenderAdapter:
    """Invokes ``print_figurine_worker.py`` via ``blender --background --factory-startup``."""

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

    def _binary(self) -> Optional[str]:
        return self._blender_bin or _default_find_blender_binary()

    def _script(self) -> Path:
        return self._script_path if self._script_path is not None else WORKER_SCRIPT_PATH

    def availability(self) -> dict[str, Any]:
        binary = self._binary()
        script = self._script()
        if not binary:
            return {
                "blender_available": False,
                "reason": "Blender binary not found (set BLENDER_BIN or install Blender).",
            }
        if not script.is_file():
            return {
                "blender_available": False,
                "reason": f"Print figurine worker script not found: {script.name}.",
            }
        return {
            "blender_available": True,
            "reason": None,
        }

    def process(
        self,
        input_mesh: Path,
        config: FigurinePrintConfig,
        out_dir: Path,
    ) -> FigurineMetrics:
        if not isinstance(config, FigurinePrintConfig):
            raise ProValidationError("config must be a FigurinePrintConfig instance.")

        resolved_input = Path(input_mesh).resolve()
        if not resolved_input.is_file():
            raise ProValidationError(f"Input mesh file not found: {resolved_input.name}.")
        if resolved_input.suffix.lower() not in ALLOWED_FIGURINE_INPUT_EXTENSIONS:
            raise ProValidationError("Input mesh must be a .glb or .obj file.")

        status = self.availability()
        if not status["blender_available"]:
            raise ProEngineUnavailableError(status["reason"] or "Blender is unavailable.")

        binary = self._binary()
        assert binary is not None
        script = self._script().resolve()
        resolved_out = Path(out_dir).resolve()
        resolved_out.mkdir(parents=True, exist_ok=True)
        effective_timeout = resolve_figurine_timeout_s(self._timeout_s)
        execute = self._runner or subprocess.run

        with tempfile.TemporaryDirectory(prefix="figurine_job_") as tmp_dir:
            tmp_root = Path(tmp_dir)
            config_path = tmp_root / "config.json"
            metrics_path = tmp_root / "metrics.json"
            config_path.write_text(
                json.dumps(config.to_worker_config(), indent=2),
                encoding="utf-8",
            )
            cmd = [
                binary,
                "--background",
                "--factory-startup",
                "--python-exit-code",
                "1",
                "--python",
                str(script),
                "--",
                "--input",
                str(resolved_input),
                "--config",
                str(config_path),
                "--out-dir",
                str(resolved_out),
                "--metrics",
                str(metrics_path),
            ]
            try:
                proc = execute(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=effective_timeout,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise ProBlenderError(
                    f"Print figurine Blender worker timed out after {effective_timeout}s."
                ) from exc
            except OSError as exc:
                raise ProBlenderError(
                    f"Print figurine Blender worker could not be started ({type(exc).__name__})."
                ) from exc

            returncode = int(getattr(proc, "returncode", 1))
            if returncode != 0:
                tail = (
                    f"{getattr(proc, 'stderr', '') or ''}\n{getattr(proc, 'stdout', '') or ''}"
                ).strip()[-800:]
                raise ProBlenderError(
                    f"Print figurine Blender worker failed (exit={returncode}): {tail}"
                )

            if not metrics_path.is_file():
                raise ProBlenderError("Print figurine Blender worker did not write metrics JSON.")
            try:
                raw_metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
                metrics = FigurineMetrics.from_dict(raw_metrics)
            except (OSError, json.JSONDecodeError, ProValidationError) as exc:
                raise ProBlenderError(f"Invalid print figurine worker metrics: {exc}") from exc

        expected_files = ["figurine.stl", "figurine.glb"]
        if config.add_base and config.base_mode is FigurineBaseMode.SEPARATE:
            expected_files.append("base.stl")

        for filename in expected_files:
            if filename not in metrics.files:
                raise ProBlenderError(
                    f"Print figurine metrics missing expected file '{filename}'."
                )
            target = resolved_out / filename
            if not target.is_file() or target.stat().st_size == 0:
                raise ProBlenderError(f"Print figurine worker did not produce '{filename}'.")

        return metrics


__all__ = [
    "DEFAULT_FIGURINE_TIMEOUT_S",
    "FigurineBlenderAdapter",
    "WORKER_SCRIPT_PATH",
    "resolve_figurine_timeout_s",
]
