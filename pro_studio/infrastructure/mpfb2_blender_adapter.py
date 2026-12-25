"""Subprocess adapter running the isolated MPFB2 Blender worker for B2 Phase 1."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Optional

from pro_studio.domain.errors import (
    ProBlenderError,
    ProEngineUnavailableError,
    ProValidationError,
)
from pro_studio.domain.humanoid import HumanoidMetrics, HumanoidSpec
from pro_studio.infrastructure.wardrobe_catalog import DEFAULT_WARDROBE_ROOT

MPFB_ADDON_ID = "bl_ext.blender_org.mpfb"
EXIT_MPFB_UNAVAILABLE = 2
DEFAULT_HUMANOID_TIMEOUT_S = 300
WORKER_SCRIPT_PATH: Path = (
    Path(__file__).resolve().parent / "blender" / "mpfb2_humanoid_worker.py"
)


def _default_find_blender_binary() -> Optional[str]:
    from pro_studio.infrastructure.free_bridge import ensure_free_submodule_on_path

    ensure_free_submodule_on_path()
    from studio.infrastructure.blender.blender_adapter import find_blender_binary

    return find_blender_binary()


def _detect_mpfb2_extension_dir() -> bool:
    """Fast filesystem check for Blender's installed blender_org/mpfb extension directory."""
    config_root = Path(os.environ.get("BLENDER_USER_CONFIG", Path.home() / ".config" / "blender"))
    if not config_root.is_dir():
        return False
    return any(
        candidate.is_dir() and (candidate / "__init__.py").is_file()
        for candidate in config_root.glob("*/extensions/blender_org/mpfb")
    )


def resolve_humanoid_timeout_s(override: Optional[int] = None) -> int:
    if override is not None:
        return max(15, int(override))
    raw = os.environ.get("PRO_BLENDER_TIMEOUT_S", "").strip()
    try:
        return max(15, int(raw)) if raw else DEFAULT_HUMANOID_TIMEOUT_S
    except ValueError:
        return DEFAULT_HUMANOID_TIMEOUT_S


class Mpfb2BlenderAdapter:
    """Invokes ``mpfb2_humanoid_worker.py`` via headless Blender subprocess (no --factory-startup)."""

    def __init__(
        self,
        *,
        blender_bin: Optional[str] = None,
        timeout_s: Optional[int] = None,
        runner: Optional[Callable[..., Any]] = None,
        script_path: Optional[Path] = None,
        addon_probe: Optional[Callable[[], bool]] = None,
        wardrobe_root: Optional[Path] = None,
    ) -> None:
        self._blender_bin = blender_bin
        self._timeout_s = timeout_s
        self._runner = runner
        self._script_path = Path(script_path) if script_path is not None else None
        self._addon_probe = addon_probe
        self._wardrobe_root = (
            Path(wardrobe_root).resolve() if wardrobe_root is not None else DEFAULT_WARDROBE_ROOT
        )

    def _binary(self) -> Optional[str]:
        return self._blender_bin or _default_find_blender_binary()

    def _script(self) -> Path:
        return self._script_path if self._script_path is not None else WORKER_SCRIPT_PATH

    def availability(self) -> dict[str, Any]:
        binary = self._binary()
        script = self._script()
        blender_ok = bool(binary) and script.is_file()
        if not binary:
            return {
                "blender_available": False,
                "mpfb2_available": False,
                "reason": "Blender binary not found (set BLENDER_BIN or install Blender).",
            }
        if not script.is_file():
            return {
                "blender_available": False,
                "mpfb2_available": False,
                "reason": f"MPFB2 worker script not found: {script.name}.",
            }
        probe = self._addon_probe or _detect_mpfb2_extension_dir
        mpfb2_ok = bool(probe())
        reason = None if mpfb2_ok else f"MPFB2 extension ({MPFB_ADDON_ID}) not detected."
        return {
            "blender_available": blender_ok,
            "mpfb2_available": mpfb2_ok,
            "reason": reason,
        }

    def generate(self, spec: HumanoidSpec, out_dir: Path) -> HumanoidMetrics:
        status = self.availability()
        if not status["blender_available"]:
            raise ProEngineUnavailableError(status["reason"] or "Blender is unavailable.")
        if not status["mpfb2_available"]:
            raise ProEngineUnavailableError(
                status["reason"] or f"MPFB2 extension ({MPFB_ADDON_ID}) is unavailable."
            )

        binary = self._binary()
        assert binary is not None
        script = self._script().resolve()
        resolved_out = Path(out_dir).resolve()
        resolved_out.mkdir(parents=True, exist_ok=True)
        effective_timeout = resolve_humanoid_timeout_s(self._timeout_s)
        execute = self._runner or subprocess.run

        with tempfile.TemporaryDirectory(prefix="mpfb2_job_") as tmp_dir:
            tmp_root = Path(tmp_dir)
            config_path = tmp_root / "config.json"
            metrics_path = tmp_root / "metrics.json"
            worker_config = spec.to_worker_config()
            worker_config["wardrobe_root"] = str(self._wardrobe_root)
            config_path.write_text(
                json.dumps(worker_config, indent=2),
                encoding="utf-8",
            )
            cmd = [
                binary,
                "--background",
                "--python-exit-code",
                "1",
                "--python",
                str(script),
                "--",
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
                    f"MPFB2 Blender worker timed out after {effective_timeout}s."
                ) from exc
            except OSError as exc:
                raise ProBlenderError(
                    f"MPFB2 Blender worker could not be started ({type(exc).__name__})."
                ) from exc

            returncode = int(getattr(proc, "returncode", 1))
            if returncode == EXIT_MPFB_UNAVAILABLE:
                raise ProEngineUnavailableError(
                    f"MPFB2 extension ({MPFB_ADDON_ID}) is not installed or could not be enabled."
                )
            if returncode != 0:
                tail = (
                    f"{getattr(proc, 'stderr', '') or ''}\n{getattr(proc, 'stdout', '') or ''}"
                ).strip()[-800:]
                raise ProBlenderError(
                    f"MPFB2 Blender worker failed (exit={returncode}): {tail}"
                )

            if not metrics_path.is_file():
                raise ProBlenderError("MPFB2 Blender worker did not write metrics JSON.")
            try:
                raw_metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
                metrics = HumanoidMetrics.from_dict(raw_metrics)
            except (OSError, json.JSONDecodeError, ProValidationError) as exc:
                raise ProBlenderError(f"Invalid MPFB2 worker metrics: {exc}") from exc

        expected_files = ["humanoid.glb"] + (["humanoid.fbx"] if spec.export_fbx else [])
        for filename in expected_files:
            if filename not in metrics.files:
                raise ProBlenderError(f"MPFB2 metrics missing expected file '{filename}'.")
            target = resolved_out / filename
            if not target.is_file() or target.stat().st_size == 0:
                raise ProBlenderError(f"MPFB2 worker did not produce '{filename}'.")
        return metrics


__all__ = [
    "DEFAULT_HUMANOID_TIMEOUT_S",
    "EXIT_MPFB_UNAVAILABLE",
    "MPFB_ADDON_ID",
    "Mpfb2BlenderAdapter",
    "WORKER_SCRIPT_PATH",
    "resolve_humanoid_timeout_s",
]
