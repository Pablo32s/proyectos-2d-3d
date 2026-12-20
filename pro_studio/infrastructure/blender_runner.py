"""Shared headless Blender subprocess runner for Pro bpy scripts (CPU-only, zero VRAM)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from pro_studio.domain.errors import ProBlenderError
from studio.infrastructure.blender.blender_adapter import find_blender_binary

DEFAULT_BLENDER_TIMEOUT_S = 900


def resolve_timeout_s(override: Optional[int] = None) -> int:
    if override is not None:
        return max(15, int(override))
    raw = os.environ.get("PRO_BLENDER_TIMEOUT_S", "").strip()
    try:
        return max(15, int(raw)) if raw else DEFAULT_BLENDER_TIMEOUT_S
    except ValueError:
        return DEFAULT_BLENDER_TIMEOUT_S


def run_blender_script(
    script_path: Path,
    script_args: Sequence[str],
    *,
    blender_bin: Optional[str] = None,
    timeout_s: Optional[int] = None,
    runner: Optional[Callable[..., Any]] = None,
) -> Any:
    """Run ``blender --background --factory-startup --python <script> -- <args>``."""
    binary = blender_bin or find_blender_binary()
    if not binary:
        raise ProBlenderError(
            "Headless Blender binary is not available (set BLENDER_BIN or install Blender)."
        )
    script = Path(script_path).resolve()
    if not script.is_file():
        raise ProBlenderError(f"Blender script not found: {script.name}")
    cmd = [
        binary,
        "--background",
        "--factory-startup",
        "--python",
        str(script),
        "--",
        *[str(arg) for arg in script_args],
    ]
    effective_timeout = resolve_timeout_s(timeout_s)
    execute = runner or subprocess.run
    try:
        proc = execute(cmd, capture_output=True, text=True, timeout=effective_timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise ProBlenderError(
            f"Headless Blender timed out after {effective_timeout}s executing {script.name}."
        ) from exc
    except OSError as exc:
        raise ProBlenderError(
            f"Headless Blender could not be started ({type(exc).__name__})."
        ) from exc
    if int(getattr(proc, "returncode", 1)) != 0:
        tail = (f"{getattr(proc, 'stderr', '') or ''}\n{getattr(proc, 'stdout', '') or ''}").strip()[-800:]
        raise ProBlenderError(
            f"Headless Blender failed (exit={getattr(proc, 'returncode', '?')}) in {script.name}: {tail}"
        )
    return proc
