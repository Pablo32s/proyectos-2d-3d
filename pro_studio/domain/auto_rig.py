"""Immutable value objects for B3 AI auto-rigging of non-human `game_creature` meshes.

Isolated extension of the `game_creature` pipeline: reuses `TargetEngine` from
`pro_studio.domain.game_presets` with zero coupling to `game_humanoid` or `pixel_art`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.game_presets import TargetEngine

SUPPORTED_INPUT_EXTENSIONS: tuple[str, ...] = (".glb", ".gltf", ".obj", ".fbx")
DEFAULT_UNIRIG_SEED: int = 42
MAX_AUTO_RIG_SEED: int = 2**31 - 1
DEFAULT_UNIRIG_TIMEOUT_S: int = 600
MIN_UNIRIG_TIMEOUT_S: int = 30
MAX_UNIRIG_TIMEOUT_S: int = 3600
MAX_AUTO_RIG_UPLOAD_BYTES: int = 200 * 1024 * 1024


class AutoRigBackend(str, Enum):
    """Supported auto-rigging backends for non-human creatures."""

    UNIRIG = "unirig"

    @classmethod
    def parse(cls, value: str) -> "AutoRigBackend":
        if not isinstance(value, str):
            raise ProValidationError("auto_rig backend must be a string.")
        try:
            return cls(value.lower().strip())
        except ValueError as exc:
            allowed = sorted(item.value for item in cls)
            raise ProValidationError(f"auto_rig backend must be one of {allowed}.") from exc


def _validate_int(name: str, value: object, *, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProValidationError(f"{name} must be an integer.")
    if not (minimum <= value <= maximum):
        raise ProValidationError(f"{name} must be between {minimum} and {maximum}.")
    return value


@dataclass(frozen=True)
class AutoRigConfig:
    """Validated parameters for a single creature auto-rigging job."""

    target_engine: TargetEngine = TargetEngine.UNIVERSAL_GLB
    backend: AutoRigBackend = AutoRigBackend.UNIRIG
    seed: int = DEFAULT_UNIRIG_SEED
    timeout_seconds: int = DEFAULT_UNIRIG_TIMEOUT_S
    keep_intermediates: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.target_engine, TargetEngine):
            raise ProValidationError("AutoRigConfig.target_engine must be a TargetEngine.")
        if not isinstance(self.backend, AutoRigBackend):
            raise ProValidationError("AutoRigConfig.backend must be an AutoRigBackend.")
        _validate_int("AutoRigConfig.seed", self.seed, minimum=0, maximum=MAX_AUTO_RIG_SEED)
        _validate_int(
            "AutoRigConfig.timeout_seconds",
            self.timeout_seconds,
            minimum=MIN_UNIRIG_TIMEOUT_S,
            maximum=MAX_UNIRIG_TIMEOUT_S,
        )
        if not isinstance(self.keep_intermediates, bool):
            raise ProValidationError("AutoRigConfig.keep_intermediates must be a boolean.")


@dataclass(frozen=True)
class AutoRigAvailability:
    """Runtime readiness snapshot for an isolated auto-rigging backend."""

    available: bool
    backend: AutoRigBackend = AutoRigBackend.UNIRIG
    repo_dir: Optional[str] = None
    python_bin: Optional[str] = None
    scripts_found: tuple[str, ...] = ()
    missing_items: tuple[str, ...] = ()
    warning: Optional[str] = None

    def __post_init__(self) -> None:
        if not isinstance(self.available, bool):
            raise ProValidationError("AutoRigAvailability.available must be a boolean.")
        if not isinstance(self.backend, AutoRigBackend):
            raise ProValidationError("AutoRigAvailability.backend must be an AutoRigBackend.")

    def to_dict(self) -> dict[str, object]:
        return {
            "available": self.available,
            "backend": self.backend.value,
            "repo_dir": self.repo_dir,
            "python_bin": self.python_bin,
            "scripts_found": list(self.scripts_found),
            "missing_items": list(self.missing_items),
            "warning": self.warning,
        }


@dataclass(frozen=True)
class AutoRigRequest:
    """Filesystem inputs and target paths for one auto-rig adapter invocation."""

    input_mesh_path: Path
    output_glb_path: Path
    work_dir: Path
    config: AutoRigConfig = field(default_factory=AutoRigConfig)

    def __post_init__(self) -> None:
        for name in ("input_mesh_path", "output_glb_path", "work_dir"):
            if not isinstance(getattr(self, name), Path):
                raise ProValidationError(f"AutoRigRequest.{name} must be a Path.")
        if self.input_mesh_path.suffix.lower() not in SUPPORTED_INPUT_EXTENSIONS:
            raise ProValidationError(
                f"AutoRigRequest.input_mesh_path must use one of {list(SUPPORTED_INPUT_EXTENSIONS)}."
            )
        if self.output_glb_path.suffix.lower() != ".glb":
            raise ProValidationError("AutoRigRequest.output_glb_path must end with '.glb'.")
        if not isinstance(self.config, AutoRigConfig):
            raise ProValidationError("AutoRigRequest.config must be an AutoRigConfig.")


@dataclass(frozen=True)
class AutoRigArtifacts:
    """Verified outputs returned by an auto-rigging adapter."""

    rigged_glb_path: Path
    joint_count: int
    skin_count: int
    target_engine: TargetEngine
    backend_used: str
    skeleton_fbx_path: Optional[Path] = None
    skin_fbx_path: Optional[Path] = None
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.rigged_glb_path, Path):
            raise ProValidationError("AutoRigArtifacts.rigged_glb_path must be a Path.")
        _validate_int("AutoRigArtifacts.joint_count", self.joint_count, minimum=0, maximum=10000)
        _validate_int("AutoRigArtifacts.skin_count", self.skin_count, minimum=0, maximum=1000)
        if not isinstance(self.target_engine, TargetEngine):
            raise ProValidationError("AutoRigArtifacts.target_engine must be a TargetEngine.")
        if not isinstance(self.backend_used, str) or not self.backend_used.strip():
            raise ProValidationError("AutoRigArtifacts.backend_used must be a non-empty string.")
        for name in ("skeleton_fbx_path", "skin_fbx_path"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, Path):
                raise ProValidationError(f"AutoRigArtifacts.{name} must be a Path or None.")


__all__ = [
    "SUPPORTED_INPUT_EXTENSIONS",
    "DEFAULT_UNIRIG_SEED",
    "MAX_AUTO_RIG_SEED",
    "DEFAULT_UNIRIG_TIMEOUT_S",
    "MIN_UNIRIG_TIMEOUT_S",
    "MAX_UNIRIG_TIMEOUT_S",
    "MAX_AUTO_RIG_UPLOAD_BYTES",
    "AutoRigBackend",
    "AutoRigConfig",
    "AutoRigAvailability",
    "AutoRigRequest",
    "AutoRigArtifacts",
]
