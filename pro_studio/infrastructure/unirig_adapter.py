"""Subprocess adapter isolating UniRig in its own Python 3.11 venv (12 GB VRAM / 15 GB RAM).

Executes the upstream 3-stage pipeline as three sequential OS subprocesses:
1. ``launch/inference/generate_skeleton.sh``
2. ``launch/inference/generate_skin.sh``
3. ``launch/inference/merge.sh``

Running each stage in a separate subprocess guarantees strict VRAM and RAM teardown
by the OS kernel before the next stage loads its checkpoint.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Optional

from pro_studio.domain.auto_rig import (
    DEFAULT_UNIRIG_TIMEOUT_S,
    AutoRigArtifacts,
    AutoRigAvailability,
    AutoRigBackend,
    AutoRigRequest,
)
from pro_studio.domain.errors import ProDomainError, ProEngineUnavailableError
from pro_studio.infrastructure.glb_rig_inspector import inspect_glb_rig

_SKELETON_SCRIPT = Path("launch") / "inference" / "generate_skeleton.sh"
_SKIN_SCRIPT = Path("launch") / "inference" / "generate_skin.sh"
_MERGE_SCRIPT = Path("launch") / "inference" / "merge.sh"
_REQUIRED_SCRIPTS: tuple[Path, ...] = (_SKELETON_SCRIPT, _SKIN_SCRIPT, _MERGE_SCRIPT)
_STDERR_TAIL_LIMIT = 500


def _resolve_python_bin(
    python_bin: Optional[Path | str],
    venv_dir: Optional[Path | str],
) -> Optional[Path]:
    if python_bin is not None:
        return Path(python_bin).expanduser()
    env_python = os.environ.get("UNIRIG_PYTHON", "").strip()
    if env_python:
        return Path(env_python).expanduser()
    if venv_dir is not None:
        return Path(venv_dir).expanduser() / "bin" / "python"
    env_venv = os.environ.get("UNIRIG_VENV", "").strip()
    if env_venv:
        return Path(env_venv).expanduser() / "bin" / "python"
    return Path.home() / "UniRig" / "venv" / "bin" / "python"


def _resolve_repo_dir(repo_dir: Optional[Path | str]) -> Path:
    if repo_dir is not None:
        return Path(repo_dir).expanduser()
    env_repo = os.environ.get("UNIRIG_REPO_DIR", "").strip()
    if env_repo:
        return Path(env_repo).expanduser()
    return Path.home() / "UniRig"


def _tail(text: Optional[str], limit: int = _STDERR_TAIL_LIMIT) -> str:
    if not text:
        return ""
    cleaned = text.strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[-limit:]


class UniRigSubprocessAdapter:
    """Invokes an isolated UniRig checkout + Python 3.11 venv via ``subprocess.run``."""

    def __init__(
        self,
        *,
        repo_dir: Optional[Path | str] = None,
        venv_dir: Optional[Path | str] = None,
        python_bin: Optional[Path | str] = None,
        default_timeout_s: Optional[int] = None,
        runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    ) -> None:
        self._repo_dir = _resolve_repo_dir(repo_dir)
        self._python_bin = _resolve_python_bin(python_bin, venv_dir)
        env_timeout = os.environ.get("UNIRIG_TIMEOUT_S", "").strip()
        if default_timeout_s is not None:
            self._default_timeout_s = default_timeout_s
        elif env_timeout.isdigit():
            self._default_timeout_s = int(env_timeout)
        else:
            self._default_timeout_s = DEFAULT_UNIRIG_TIMEOUT_S
        self._runner = runner

    @property
    def default_timeout_s(self) -> int:
        return self._default_timeout_s

    def availability(self) -> AutoRigAvailability:
        """Inspect checkout, inference scripts, and isolated venv without loading any model."""
        repo = self._repo_dir
        py_bin = self._python_bin
        missing: list[str] = []
        found_scripts: list[str] = []

        if not repo.is_dir():
            missing.append(f"repo_dir ({repo})")
        else:
            for rel in _REQUIRED_SCRIPTS:
                if (repo / rel).is_file():
                    found_scripts.append(rel.as_posix())
                else:
                    missing.append(rel.as_posix())

        if py_bin is None or not py_bin.is_file() or not os.access(py_bin, os.X_OK):
            missing.append(f"python_bin ({py_bin})")

        if shutil.which("bash") is None:
            missing.append("bash")

        available = not missing
        warning = None
        if not available:
            warning = (
                "UniRig is not installed in an isolated Python 3.11 venv yet. "
                "Set UNIRIG_REPO_DIR and UNIRIG_PYTHON (or UNIRIG_VENV) to enable execution."
            )
        return AutoRigAvailability(
            available=available,
            backend=AutoRigBackend.UNIRIG,
            repo_dir=str(repo),
            python_bin=str(py_bin) if py_bin is not None else None,
            scripts_found=tuple(found_scripts),
            missing_items=tuple(missing),
            warning=warning,
        )

    def _build_subprocess_env(self) -> dict[str, str]:
        env: dict[str, str] = {
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
        }
        for key in (
            "HOME",
            "USER",
            "LANG",
            "LC_ALL",
            "TMPDIR",
            "CUDA_VISIBLE_DEVICES",
            "HF_HOME",
            "HF_HUB_OFFLINE",
            "TORCH_HOME",
            "VIRTUAL_ENV",
        ):
            val = os.environ.get(key)
            if val is not None:
                env[key] = val

        base_path = os.environ.get("PATH", "/usr/bin:/bin")
        if self._python_bin is not None:
            venv_bin = str(self._python_bin.parent)
            env["PATH"] = f"{venv_bin}{os.pathsep}{base_path}"
            env["VIRTUAL_ENV"] = str(self._python_bin.parent.parent)
        else:
            env["PATH"] = base_path
        return env

    def _run_stage(
        self,
        *,
        stage_name: str,
        argv: list[str],
        env: dict[str, str],
        timeout_s: int,
        expected_output: Path,
    ) -> None:
        try:
            proc = self._runner(
                argv,
                cwd=str(self._repo_dir),
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ProDomainError(
                f"UniRig stage '{stage_name}' timed out after {timeout_s}s."
            ) from exc
        except OSError as exc:
            raise ProEngineUnavailableError(
                f"Could not launch UniRig stage '{stage_name}': {type(exc).__name__}"
            ) from exc

        if proc.returncode != 0:
            detail = _tail(getattr(proc, "stderr", "") or getattr(proc, "stdout", ""))
            suffix = f": {detail}" if detail else "."
            raise ProDomainError(
                f"UniRig stage '{stage_name}' failed (exit {proc.returncode}){suffix}"
            )

        if not expected_output.is_file() or expected_output.stat().st_size == 0:
            raise ProDomainError(
                f"UniRig stage '{stage_name}' completed without producing '{expected_output.name}'."
            )

    def rig(self, request: AutoRigRequest) -> AutoRigArtifacts:
        """Run skeleton → skin → merge sequentially and validate the rigged `.glb`."""
        snapshot = self.availability()
        if not snapshot.available:
            missing = ", ".join(snapshot.missing_items)
            raise ProEngineUnavailableError(
                f"UniRig isolated backend is unavailable (missing: {missing})."
            )

        if not request.input_mesh_path.is_file():
            raise ProDomainError(f"Input mesh not found: {request.input_mesh_path.name}")

        request.work_dir.mkdir(parents=True, exist_ok=True)
        request.output_glb_path.parent.mkdir(parents=True, exist_ok=True)

        cfg = request.config
        env = self._build_subprocess_env()
        bash_bin = shutil.which("bash") or "bash"

        stem = request.output_glb_path.stem.removesuffix("_rigged") or "creature"
        target_dir = request.output_glb_path.parent if cfg.keep_intermediates else request.work_dir
        skeleton_fbx = (target_dir / f"{stem}_skeleton.fbx").resolve()
        skin_fbx = (target_dir / f"{stem}_skin.fbx").resolve()
        output_glb = request.output_glb_path.resolve()

        succeeded = False
        try:
            self._run_stage(
                stage_name="skeleton",
                argv=[
                    bash_bin,
                    str(self._repo_dir / _SKELETON_SCRIPT),
                    "--input",
                    str(request.input_mesh_path.resolve()),
                    "--output",
                    str(skeleton_fbx),
                    "--seed",
                    str(cfg.seed),
                ],
                env=env,
                timeout_s=cfg.timeout_seconds,
                expected_output=skeleton_fbx,
            )
            self._run_stage(
                stage_name="skin",
                argv=[
                    bash_bin,
                    str(self._repo_dir / _SKIN_SCRIPT),
                    "--input",
                    str(skeleton_fbx),
                    "--output",
                    str(skin_fbx),
                ],
                env=env,
                timeout_s=cfg.timeout_seconds,
                expected_output=skin_fbx,
            )
            self._run_stage(
                stage_name="merge",
                argv=[
                    bash_bin,
                    str(self._repo_dir / _MERGE_SCRIPT),
                    "--source",
                    str(skin_fbx),
                    "--target",
                    str(request.input_mesh_path.resolve()),
                    "--output",
                    str(output_glb),
                ],
                env=env,
                timeout_s=cfg.timeout_seconds,
                expected_output=output_glb,
            )

            summary = inspect_glb_rig(output_glb)
            if summary.skin_count == 0 or summary.joint_count == 0:
                raise ProDomainError(
                    "UniRig merge output does not contain a valid skin/joint hierarchy."
                )

            warnings = list(summary.warnings)
            warnings.append(
                "UniRig exports deform bones only (no IK/control rig)."
            )
            succeeded = True
            return AutoRigArtifacts(
                rigged_glb_path=output_glb,
                joint_count=summary.joint_count,
                skin_count=summary.skin_count,
                target_engine=cfg.target_engine,
                backend_used="unirig:subprocess",
                skeleton_fbx_path=skeleton_fbx if cfg.keep_intermediates else None,
                skin_fbx_path=skin_fbx if cfg.keep_intermediates else None,
                warnings=tuple(warnings),
            )
        finally:
            if not cfg.keep_intermediates:
                for temp_path in (skeleton_fbx, skin_fbx):
                    try:
                        temp_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                try:
                    if request.work_dir.is_dir() and not any(request.work_dir.iterdir()):
                        request.work_dir.rmdir()
                except OSError:
                    pass
            if not succeeded:
                try:
                    output_glb.unlink(missing_ok=True)
                except OSError:
                    pass


__all__ = ["UniRigSubprocessAdapter"]
