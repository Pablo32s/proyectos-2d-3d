"""Loose-cloth quad verification and ``cloth_pin`` vertex-group/attribute tagging.

Pure weight computation is decoupled from ``bpy`` so unit tests can verify pinning math
on host CPU without launching Blender.
"""

from __future__ import annotations

from typing import Any, Sequence

CLOTH_PIN_GROUP = "cloth_pin"


def compute_cloth_pin_weights(
    z_coords: Sequence[float],
    *,
    top_ratio: float = 0.16,
) -> list[float]:
    """Compute per-vertex ``cloth_pin`` weights in ``[0.0, 1.0]`` anchored at the top edge.

    Top ``top_ratio`` of the garment's Z span receives weight ``1.0``, followed by a smooth
    linear falloff band of width ``0.5 * top_ratio`` down to ``0.0`` for free-flowing cloth.
    """
    if not z_coords:
        return []
    z_min = min(z_coords)
    z_max = max(z_coords)
    span = z_max - z_min
    if span <= 1e-6:
        return [1.0 for _ in z_coords]

    ratio = max(0.02, min(0.85, float(top_ratio)))
    pin_start = z_max - span * ratio
    falloff_end = z_max - span * min(0.98, ratio * 1.5)
    falloff_span = max(pin_start - falloff_end, 1e-6)

    weights: list[float] = []
    for z in z_coords:
        if z >= pin_start:
            weights.append(1.0)
        elif z >= falloff_end:
            weights.append(round((z - falloff_end) / falloff_span, 4))
        else:
            weights.append(0.0)
    return weights


def tag_loose_cloth(obj: Any, *, top_ratio: float = 0.16) -> list[str]:
    """Verify quad topology and tag ``cloth_pin`` Vertex Group + vertex color attribute for engines."""
    warnings: list[str] = []
    mesh = obj.data
    non_quads = sum(1 for poly in mesh.polygons if len(poly.vertices) != 4)
    if non_quads:
        warnings.append(
            f"Loose cloth mesh '{obj.name}' has {non_quads} non-quad polygons; uniform quads are recommended."
        )

    z_coords = [float(v.co.z) for v in mesh.vertices]
    weights = compute_cloth_pin_weights(z_coords, top_ratio=top_ratio)

    existing = obj.vertex_groups.get(CLOTH_PIN_GROUP)
    if existing is not None:
        obj.vertex_groups.remove(existing)
    vg = obj.vertex_groups.new(name=CLOTH_PIN_GROUP)
    for idx, weight in enumerate(weights):
        if weight > 0.0:
            vg.add([idx], float(weight), "REPLACE")

    # Export a matching per-vertex FLOAT attribute prefixed with '_' (glTF 2.0 custom attribute
    # spec -> '_CLOTH_PIN') so engines read cloth_pin weights without tinting PBR COLOR_0 albedo.
    attr_name = f"_{CLOTH_PIN_GROUP}"
    mesh_attrs = getattr(mesh, "attributes", None)
    if mesh_attrs is not None:
        if attr_name in mesh_attrs:
            mesh_attrs.remove(mesh_attrs[attr_name])
        attr = mesh_attrs.new(name=attr_name, type="FLOAT", domain="POINT")
        for idx, weight in enumerate(weights):
            attr.data[idx].value = float(weight)

    obj["cloth_pin_vertex_group"] = CLOTH_PIN_GROUP
    obj["cloth_pin_attribute"] = attr_name.upper()
    obj["loose_cloth"] = True
    return warnings


__all__ = ["CLOTH_PIN_GROUP", "compute_cloth_pin_weights", "tag_loose_cloth"]
