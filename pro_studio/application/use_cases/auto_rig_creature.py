"""Use case for B3 AI auto-rigging of non-human `game_creature` assets via UniRig."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Optional

from pro_studio.application.auto_rig_dtos import AutoRigCommand, AutoRigResult
from pro_studio.domain.auto_rig import (
    DEFAULT_UNIRIG_SEED,
    DEFAULT_UNIRIG_TIMEOUT_S,
    MAX_AUTO_RIG_UPLOAD_BYTES,
    SUPPORTED_INPUT_EXTENSIONS,
    AutoRigConfig,
    AutoRigRequest,
)
from pro_studio.domain.auto_rig_ports import AutoRigPort, AutoRigRepositoryPort
from pro_studio.domain.errors import ProEngineUnavailableError, ProValidationError
from pro_studio.domain.game_presets import TargetEngine

_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9._-]+")
_ENGINE_OPTIONS: tuple[dict[str, str], ...] = (
    {
        "id": TargetEngine.UNIVERSAL_GLB.value,
        "label": "Universal GLB (glTF 2.0)",
        "note": "Deform bones + JOINTS_0/WEIGHTS_0 (top-4 normalized).",
    },
    {
        "id": TargetEngine.GODOT.value,
        "label": "Godot 4",
        "note": "Import .glb directly; Skeleton3D receives UniRig deform bones.",
    },
    {
        "id": TargetEngine.UNITY.value,
        "label": "Unity",
        "note": "Use glTFast or import generic rig from the rigged .glb.",
    },
    {
        "id": TargetEngine.UNREAL.value,
        "label": "Unreal Engine",
        "note": "Interchange glTF import as Skeletal Mesh (deform bones).",
    },
)


def sanitize_mesh_filename(raw_name: Optional[str]) -> tuple[str, str]:
    """Return ``(safe_input_filename, safe_stem)`` for an uploaded 3D mesh.

    Strips any path components and enforces ``SUPPORTED_INPUT_EXTENSIONS``.
    """
    raw = (raw_name or "").replace("\\", "/").strip()
    leaf = PurePosixPath(raw).name if raw else ""
    if not leaf or leaf in (".", ".."):
        raise ProValidationError("Uploaded mesh must have a valid filename.")

    suffix = PurePosixPath(leaf).suffix.lower()
    if suffix not in SUPPORTED_INPUT_EXTENSIONS:
        raise ProValidationError(
            f"Unsupported mesh format '{suffix or 'none'}'. "
            f"Allowed: {list(SUPPORTED_INPUT_EXTENSIONS)}."
        )

    stem_raw = PurePosixPath(leaf).stem
    stem = _SAFE_STEM_RE.sub("_", stem_raw).strip("._-")
    if not stem:
        stem = "creature"
    stem = stem[:48]
    return f"input{suffix}", stem


class AutoRigCreatureUseCase:
    """Orchestrates validation, isolated storage, and UniRig subprocess execution."""

    def __init__(
        self,
        *,
        auto_rig: AutoRigPort,
        repository: AutoRigRepositoryPort,
        default_timeout_seconds: int = DEFAULT_UNIRIG_TIMEOUT_S,
    ) -> None:
        self._auto_rig = auto_rig
        self._repository = repository
        self._default_timeout_seconds = default_timeout_seconds

    def options(self) -> dict[str, object]:
        """Expose live UniRig availability and supported parameters for the UI."""
        snapshot = self._auto_rig.availability()
        return {
            "available": snapshot.available,
            "availability": snapshot.to_dict(),
            "default_engine": TargetEngine.UNIVERSAL_GLB.value,
            "engines": list(_ENGINE_OPTIONS),
            "supported_extensions": list(SUPPORTED_INPUT_EXTENSIONS),
            "default_seed": DEFAULT_UNIRIG_SEED,
            "default_timeout_seconds": self._default_timeout_seconds,
            "max_upload_bytes": MAX_AUTO_RIG_UPLOAD_BYTES,
        }

    def execute(self, cmd: AutoRigCommand) -> AutoRigResult:
        """Validate inputs, check backend readiness, rig mesh, and return public URLs."""
        if not isinstance(cmd.input_bytes, (bytes, bytearray)) or not cmd.input_bytes:
            raise ProValidationError("Uploaded mesh file is empty.")
        if len(cmd.input_bytes) > MAX_AUTO_RIG_UPLOAD_BYTES:
            max_mb = MAX_AUTO_RIG_UPLOAD_BYTES // (1024 * 1024)
            raise ProValidationError(f"Uploaded mesh exceeds the {max_mb} MB limit.")

        safe_input_name, safe_stem = sanitize_mesh_filename(cmd.source_filename)
        target_engine = TargetEngine.parse(cmd.target_engine)
        config = AutoRigConfig(
            target_engine=target_engine,
            seed=cmd.seed,
            timeout_seconds=cmd.timeout_seconds,
            keep_intermediates=bool(cmd.keep_intermediates),
        )

        snapshot = self._auto_rig.availability()
        if not snapshot.available:
            missing = ", ".join(snapshot.missing_items) or "unirig runtime"
            raise ProEngineUnavailableError(
                f"UniRig isolated backend is unavailable (missing: {missing})."
            )

        job_id = self._repository.allocate_job_id()
        job_dir = self._repository.prepare_job_dir(job_id)
        input_path = self._repository.save_input_mesh(job_id, safe_input_name, bytes(cmd.input_bytes))
        output_filename = f"{safe_stem}_rigged.glb"
        output_glb_path = (job_dir / output_filename).resolve()
        work_dir = (job_dir / "work").resolve()
        work_dir.mkdir(parents=True, exist_ok=True)

        request = AutoRigRequest(
            input_mesh_path=input_path,
            output_glb_path=output_glb_path,
            work_dir=work_dir,
            config=config,
        )
        artifacts = self._auto_rig.rig(request)

        skeleton_url: Optional[str] = None
        skin_url: Optional[str] = None
        if config.keep_intermediates:
            if artifacts.skeleton_fbx_path is not None and artifacts.skeleton_fbx_path.is_file():
                skeleton_url = self._repository.public_url(
                    job_id, artifacts.skeleton_fbx_path.name
                )
            if artifacts.skin_fbx_path is not None and artifacts.skin_fbx_path.is_file():
                skin_url = self._repository.public_url(job_id, artifacts.skin_fbx_path.name)

        return AutoRigResult(
            job_id=job_id,
            filename=artifacts.rigged_glb_path.name,
            glb_url=self._repository.public_url(job_id, artifacts.rigged_glb_path.name),
            joint_count=artifacts.joint_count,
            skin_count=artifacts.skin_count,
            target_engine=artifacts.target_engine.value,
            backend_used=artifacts.backend_used,
            skeleton_fbx_url=skeleton_url,
            skin_fbx_url=skin_url,
            warnings=artifacts.warnings,
        )


__all__ = ["AutoRigCreatureUseCase", "sanitize_mesh_filename"]
