"""Minimal stdlib-only GLB v2 rig inspector (zero bpy, trimesh, or torch imports)."""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from pathlib import Path

from pro_studio.domain.errors import ProDomainError

_GLB_MAGIC = b"glTF"
_GLB_VERSION = 2
_JSON_CHUNK_TYPE = 0x4E4F534A  # b"JSON" little-endian
_HEADER_SIZE = 12
_CHUNK_HEADER_SIZE = 8


@dataclass(frozen=True)
class GlbRigSummary:
    """Extracted glTF 2.0 skinning summary for verifying an auto-rigged `.glb`."""

    skin_count: int
    joint_count: int
    has_joint_attributes: bool
    warnings: tuple[str, ...] = ()


def _parse_glb_json_chunk(raw: bytes) -> dict[str, object]:
    if len(raw) < _HEADER_SIZE + _CHUNK_HEADER_SIZE:
        raise ProDomainError("Output GLB is truncated or empty.")
    magic, version, total_length = struct.unpack_from("<4sII", raw, 0)
    if magic != _GLB_MAGIC or version != _GLB_VERSION:
        raise ProDomainError("Output file is not a valid glTF 2.0 binary (.glb).")
    if total_length > len(raw):
        raise ProDomainError("Output GLB declared length exceeds actual file size.")

    chunk_length, chunk_type = struct.unpack_from("<II", raw, _HEADER_SIZE)
    chunk_start = _HEADER_SIZE + _CHUNK_HEADER_SIZE
    chunk_end = chunk_start + chunk_length
    if chunk_type != _JSON_CHUNK_TYPE or chunk_end > len(raw):
        raise ProDomainError("Output GLB is missing a valid JSON chunk.")

    try:
        doc = json.loads(raw[chunk_start:chunk_end].decode("utf-8").rstrip("\x00 "))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProDomainError("Output GLB JSON chunk could not be decoded.") from exc
    if not isinstance(doc, dict):
        raise ProDomainError("Output GLB JSON root must be an object.")
    return doc


def inspect_glb_rig(glb_path: Path) -> GlbRigSummary:
    """Read skin/joint metadata from a `.glb` file using stdlib only."""
    try:
        raw = Path(glb_path).read_bytes()
    except OSError as exc:
        raise ProDomainError(f"Could not read rigged GLB output: {type(exc).__name__}") from exc

    doc = _parse_glb_json_chunk(raw)
    skins = doc.get("skins")
    if not isinstance(skins, list):
        skins = []

    skin_count = len(skins)
    joint_count = 0
    for skin in skins:
        if isinstance(skin, dict):
            joints = skin.get("joints")
            if isinstance(joints, list):
                joint_count = max(joint_count, len(joints))

    has_joint_attrs = False
    meshes = doc.get("meshes")
    if isinstance(meshes, list):
        for mesh in meshes:
            if not isinstance(mesh, dict):
                continue
            for primitive in mesh.get("primitives") or ():
                if not isinstance(primitive, dict):
                    continue
                attrs = primitive.get("attributes")
                if isinstance(attrs, dict) and "JOINTS_0" in attrs and "WEIGHTS_0" in attrs:
                    has_joint_attrs = True
                    break
            if has_joint_attrs:
                break

    warnings: list[str] = []
    if skin_count > 0 and not has_joint_attrs:
        warnings.append("GLB contains skins but no mesh primitive exposes JOINTS_0/WEIGHTS_0.")

    return GlbRigSummary(
        skin_count=skin_count,
        joint_count=joint_count,
        has_joint_attributes=has_joint_attrs,
        warnings=tuple(warnings),
    )


__all__ = ["GlbRigSummary", "inspect_glb_rig"]
