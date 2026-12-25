"""Pure-Python skeletal socket bone resolver across all MPFB2 built-in rigs (zero bpy)."""

from __future__ import annotations

from typing import Sequence

SOCKET_BONE_CANDIDATES: dict[str, dict[str, tuple[str, ...]]] = {
    "head": {
        "game_engine": ("head",),
        "game_engine_with_breast": ("head",),
        "mixamo": ("mixamorig:Head", "Head"),
        "mixamo_unity": ("mixamorig:Head", "Head"),
        "default": ("head",),
        "default_no_toes": ("head",),
        "cmu_mb": ("Head", "head"),
        "openpose": ("head", "Head"),
    },
    "spine_03": {
        "game_engine": ("spine_03", "spine_02"),
        "game_engine_with_breast": ("spine_03", "spine_02"),
        "mixamo": ("mixamorig:Spine2", "Spine2", "mixamorig:Spine1"),
        "mixamo_unity": ("mixamorig:Spine2", "Spine2", "mixamorig:Spine1"),
        "default": ("spine02", "spine03", "spine01"),
        "default_no_toes": ("spine02", "spine03", "spine01"),
        "cmu_mb": ("Spine1", "UpperBack", "Spine"),
        "openpose": ("spine_03", "chest", "neck"),
    },
    "hand_r": {
        "game_engine": ("hand_r",),
        "game_engine_with_breast": ("hand_r",),
        "mixamo": ("mixamorig:RightHand", "RightHand"),
        "mixamo_unity": ("mixamorig:RightHand", "RightHand"),
        "default": ("wrist.R", "hand.R", "metacarpal2.R"),
        "default_no_toes": ("wrist.R", "hand.R", "metacarpal2.R"),
        "cmu_mb": ("RightHand", "hand_r"),
        "openpose": ("hand_r", "RightHand"),
    },
}


def resolve_socket_bone_name(
    bone_names: Sequence[str],
    socket_name: str,
    rig_type: str,
) -> str | None:
    """Resolve a canonical socket (``head``, ``spine_03``, ``hand_r``) to a bone name on any rig."""
    sock = socket_name.strip().lower()
    rig = rig_type.strip().lower()
    available = list(bone_names)
    available_set = set(available)

    rig_candidates = SOCKET_BONE_CANDIDATES.get(sock, {}).get(rig, ())
    for cand in rig_candidates:
        if cand in available_set:
            return cand

    lower_map = {name.lower(): name for name in available}
    if sock in lower_map:
        return lower_map[sock]

    fallback_tokens = {
        "head": ("head",),
        "spine_03": ("spine_03", "spine2", "spine02", "chest", "spine"),
        "hand_r": ("hand_r", "righthand", "wrist.r", "hand.r"),
    }.get(sock, (sock,))

    for token in fallback_tokens:
        for name in available:
            low = name.lower()
            if token in low and not any(
                finger in low for finger in ("index", "middle", "ring", "pinky", "thumb")
            ):
                return name
    return None


__all__ = ["SOCKET_BONE_CANDIDATES", "resolve_socket_bone_name"]
