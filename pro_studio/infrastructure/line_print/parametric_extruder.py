"""Parametric 2D->3D extruder backed by manifold3d.CrossSection and trimesh.

Note: `shapely` is not installed in the target runtime venv, so this adapter uses
`manifold3d.CrossSection` (Clipper2-backed robust 2D booleans, offsets, and
connected-component decomposition) together with `manifold3d.Manifold.extrude`
and `trimesh` for guaranteed watertight STL export (`1 unit = 1 mm`).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import manifold3d as m3d
import numpy as np
import trimesh

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.line_print import (
    LinePrintPreviewResult,
    LinePrintSourceMode,
    LinePrintSpec,
    MeasureAxis,
    MeasureMode,
    MountStyle,
)

Point2D = tuple[float, float]
Ring2D = list[Point2D]

_CIRCULAR_SEGMENTS = 32
_MIN_POLY_AREA = 1e-4


def _axis_span(bounds: tuple[float, float, float, float], axis: MeasureAxis) -> float:
    min_x, min_y, max_x, max_y = bounds
    w = max_x - min_x
    h = max_y - min_y
    if axis == MeasureAxis.WIDTH:
        return w
    if axis == MeasureAxis.HEIGHT:
        return h
    return max(w, h)


def _signed_area(ring: Ring2D) -> float:
    if len(ring) < 3:
        return 0.0
    total = 0.0
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return 0.5 * total


def _clean_rings(raw_rings: list[Any]) -> list[list[list[float]]]:
    cleaned: list[list[list[float]]] = []
    for ring in raw_rings:
        pts: list[Point2D] = []
        for p in ring:
            x, y = float(p[0]), float(p[1])
            if not (math.isfinite(x) and math.isfinite(y)):
                continue
            if not pts or math.hypot(x - pts[-1][0], y - pts[-1][1]) > 1e-6:
                pts.append((x, y))
        if len(pts) >= 2 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 1e-6:
            pts.pop()
        if len(pts) >= 3 and abs(_signed_area(pts)) > _MIN_POLY_AREA:
            cleaned.append([[x, y] for x, y in pts])
    return cleaned


def _stroke_polyline_to_cross_section(polyline: list[Point2D], half_width: float) -> m3d.CrossSection | None:
    if len(polyline) < 2 or half_width <= 0.0:
        return None
    parts: list[m3d.CrossSection] = []
    for i in range(len(polyline) - 1):
        x1, y1 = polyline[i]
        x2, y2 = polyline[i + 1]
        dx = x2 - x1
        dy = y2 - y1
        seg_len = math.hypot(dx, dy)
        if seg_len < 1e-6:
            continue
        nx = -dy / seg_len * half_width
        ny = dx / seg_len * half_width
        quad = [
            [x1 + nx, y1 + ny],
            [x2 + nx, y2 + ny],
            [x2 - nx, y2 - ny],
            [x1 - nx, y1 - ny],
        ]
        parts.append(m3d.CrossSection.even_odd([quad]))
        parts.append(m3d.CrossSection.circle(half_width, _CIRCULAR_SEGMENTS).translate((x1, y1)))
    if polyline:
        parts.append(
            m3d.CrossSection.circle(half_width, _CIRCULAR_SEGMENTS).translate(polyline[-1])
        )
    if not parts:
        return None
    return m3d.CrossSection.batch_boolean(parts, m3d.OpType.Add)


def _polylines_bounds(polylines: list[Ring2D]) -> tuple[float, float, float, float]:
    xs = [pt[0] for line in polylines for pt in line]
    ys = [pt[1] for line in polylines for pt in line]
    if not xs or not ys:
        raise ProValidationError("Geometry contains no valid polylines.")
    return (min(xs), min(ys), max(xs), max(ys))


def _polygons_to_svg_path_d(polygons: list[Any], max_y: float, pad: float) -> str:
    commands: list[str] = []
    for poly in polygons:
        if len(poly) < 3:
            continue
        pts = [(float(p[0]) + pad, (max_y - float(p[1])) + pad) for p in poly]
        first_x, first_y = pts[0]
        segs = [f"M{first_x:.3f},{first_y:.3f}"]
        for x, y in pts[1:]:
            segs.append(f"L{x:.3f},{y:.3f}")
        segs.append("Z")
        commands.append(" ".join(segs))
    return " ".join(commands)


def _render_preview_svg(
    components: list[m3d.CrossSection],
    bounds: tuple[float, float, float, float],
) -> str:
    min_x, min_y, max_x, max_y = bounds
    width_mm = max(1.0, max_x - min_x)
    height_mm = max(1.0, max_y - min_y)
    pad = max(2.0, max(width_mm, height_mm) * 0.04)
    vb_w = width_mm + 2.0 * pad
    vb_h = height_mm + 2.0 * pad

    paths: list[str] = []
    for idx, comp in enumerate(components):
        shifted = comp.translate((-min_x, -min_y))
        d = _polygons_to_svg_path_d(shifted.to_polygons(), height_mm, pad)
        if not d:
            continue
        if idx == 0:
            paths.append(
                f'  <path class="contour-main" d="{d}" fill="#0f172a" fill-rule="evenodd" stroke="none"/>'
            )
        else:
            paths.append(
                f'  <path class="island-warning" d="{d}" fill="#dc2626" fill-opacity="0.85" '
                f'fill-rule="evenodd" stroke="#991b1b" stroke-width="0.35"/>'
            )

    body = "\n".join(paths)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{width_mm:.2f}mm" height="{height_mm:.2f}mm" '
        f'viewBox="0 0 {vb_w:.2f} {vb_h:.2f}" '
        f'data-outer-width-mm="{width_mm:.3f}" data-outer-height-mm="{height_mm:.3f}">\n'
        f"{body}\n"
        f"</svg>"
    )


class ParametricExtruder:
    """Scales 2D contours with exact outer/inner/center wall offsets and extrudes watertight STL."""

    def preview(
        self,
        geometry: Any,
        spec: LinePrintSpec,
    ) -> LinePrintPreviewResult:
        final_cs, inner_span_mm, warnings = self._build_2d_cross_section(geometry, spec)
        return self._make_preview_result(final_cs, inner_span_mm, warnings)

    def export_stl(
        self,
        geometry: Any,
        spec: LinePrintSpec,
        output_stl_path: Path,
    ) -> tuple[LinePrintPreviewResult, bool, int]:
        final_cs, inner_span_mm, warnings = self._build_2d_cross_section(geometry, spec)
        solid = self._build_3d_manifold(final_cs, spec)
        mesh_data = solid.to_mesh()
        vertices = np.asarray(mesh_data.vert_properties[:, :3], dtype=np.float64)
        faces = np.asarray(mesh_data.tri_verts, dtype=np.int64)
        tri_mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=True)

        if len(tri_mesh.faces) == 0:
            raise ProValidationError("Extruded mesh is empty.")

        output_path = Path(output_stl_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        tri_mesh.export(str(output_path), file_type="stl")

        preview = self._make_preview_result(final_cs, inner_span_mm, warnings)
        extents = tri_mesh.extents
        real_preview = LinePrintPreviewResult(
            svg_content=preview.svg_content,
            outer_width_mm=float(extents[0]),
            outer_height_mm=float(extents[1]),
            inner_span_mm=preview.inner_span_mm,
            island_count=preview.island_count,
            has_floating_islands=preview.has_floating_islands,
            warnings=preview.warnings,
        )
        return (real_preview, bool(tri_mesh.is_watertight), int(len(tri_mesh.faces)))

    def _build_2d_cross_section(
        self,
        geometry: Any,
        spec: LinePrintSpec,
    ) -> tuple[m3d.CrossSection, float, list[str]]:
        if not isinstance(geometry, dict):
            raise ProValidationError("Geometry payload must be a dict with polygons or polylines.")

        raw_polygons = geometry.get("polygons") or []
        raw_polylines = geometry.get("polylines") or []
        fill_rule = str(geometry.get("fill_rule", "even_odd")).lower()
        warnings: list[str] = list(spec.warnings)
        extra_warnings = geometry.get("warnings") or ()
        warnings.extend(str(w) for w in extra_warnings)

        target = spec.target_size_mm + spec.clearance_mm
        if target <= 0.0:
            raise ProValidationError(
                f"Effective target size (target_size_mm + clearance_mm = {target:.2f} mm) must be positive."
            )

        wall = spec.wall_thickness_mm
        use_polylines_only = (
            spec.source_mode == LinePrintSourceMode.PHOTO_LINEART and bool(raw_polylines)
        ) or (not raw_polygons and bool(raw_polylines))

        if use_polylines_only:
            polylines: list[Ring2D] = [
                [(float(p[0]), float(p[1])) for p in line]
                for line in raw_polylines
                if len(line) >= 2
            ]
            bounds = _polylines_bounds(polylines)
            ref_span = _axis_span(bounds, spec.measure_axis)
            if ref_span <= 1e-6:
                raise ProValidationError("Input polylines have zero extent on the measured axis.")
            scale_factor = target / ref_span
            if spec.measure_mode == MeasureMode.OUTER:
                inner_target = max(1e-3, target - wall)
                scale_factor = inner_target / ref_span
            min_x, min_y = bounds[0], bounds[1]
            scaled_lines = [
                [((x - min_x) * scale_factor, (y - min_y) * scale_factor) for x, y in line]
                for line in polylines
            ]
            half_w = wall / 2.0
            stroked_parts = [
                part
                for line in scaled_lines
                if (part := _stroke_polyline_to_cross_section(line, half_w)) is not None
            ]
            if not stroked_parts:
                raise ProValidationError("No printable wall segments could be generated from polylines.")
            final_cs = m3d.CrossSection.batch_boolean(stroked_parts, m3d.OpType.Add)
            inner_span_mm = max(0.0, target - wall) if spec.measure_mode != MeasureMode.INNER else target
        else:
            cleaned_polys = _clean_rings(raw_polygons)
            if not cleaned_polys:
                raise ProValidationError("No valid closed polygons found in geometry.")

            if fill_rule == "non_zero":
                base_cs = m3d.CrossSection.non_zero(cleaned_polys)
            else:
                base_cs = m3d.CrossSection.even_odd(cleaned_polys)

            if base_cs.is_empty():
                raise ProValidationError("Constructed 2D cross-section is empty.")

            bounds = base_cs.bounds()
            ref_span = _axis_span(bounds, spec.measure_axis)
            if ref_span <= 1e-6:
                raise ProValidationError("Input contours have zero extent on the measured axis.")

            scale_factor = target / ref_span
            min_x, min_y = bounds[0], bounds[1]
            scaled_cs = base_cs.translate((-min_x, -min_y)).scale((scale_factor, scale_factor))

            if spec.simplify_tolerance > 0.0:
                scaled_cs = scaled_cs.simplify(spec.simplify_tolerance)

            if spec.source_mode == LinePrintSourceMode.LOGO_SOLID:
                final_cs = scaled_cs
                inner_span_mm = 0.0
                if spec.measure_mode != MeasureMode.OUTER:
                    warnings.append(
                        f"logo_solid uses outer bounds ({target:.2f} mm); "
                        f"measure_mode='{spec.measure_mode.value}' wall offset applies to logo_outline."
                    )
            else:
                if spec.measure_mode == MeasureMode.OUTER:
                    outer_cs = scaled_cs
                    inner_cs = scaled_cs.offset(-wall, m3d.JoinType.Round, 2.0, _CIRCULAR_SEGMENTS)
                    if inner_cs.is_empty():
                        final_cs = outer_cs
                        inner_span_mm = 0.0
                        warnings.append(
                            f"Wall thickness ({wall:.2f} mm) fills the entire shape; "
                            "exported as a solid silhouette."
                        )
                    else:
                        final_cs = outer_cs - inner_cs
                        inner_span_mm = max(0.0, _axis_span(inner_cs.bounds(), spec.measure_axis))
                elif spec.measure_mode == MeasureMode.INNER:
                    inner_cs = scaled_cs
                    outer_cs = scaled_cs.offset(wall, m3d.JoinType.Round, 2.0, _CIRCULAR_SEGMENTS)
                    final_cs = outer_cs - inner_cs
                    inner_span_mm = _axis_span(inner_cs.bounds(), spec.measure_axis)
                else:
                    # MeasureMode.CENTER: split wall thickness +/- W/2 around the target centerline.
                    half_w = wall / 2.0
                    outer_cs = scaled_cs.offset(half_w, m3d.JoinType.Round, 2.0, _CIRCULAR_SEGMENTS)
                    inner_cs = scaled_cs.offset(-half_w, m3d.JoinType.Round, 2.0, _CIRCULAR_SEGMENTS)
                    if inner_cs.is_empty():
                        final_cs = outer_cs
                        inner_span_mm = 0.0
                    else:
                        final_cs = outer_cs - inner_cs
                        inner_span_mm = max(0.0, _axis_span(inner_cs.bounds(), spec.measure_axis))

            # Include any open SVG stroked polylines alongside closed polygons.
            if raw_polylines:
                half_w = wall / 2.0
                stroke_parts: list[m3d.CrossSection] = []
                for line in raw_polylines:
                    if len(line) < 2:
                        continue
                    scaled_line = [
                        ((float(x) - min_x) * scale_factor, (float(y) - min_y) * scale_factor)
                        for x, y in line
                    ]
                    part = _stroke_polyline_to_cross_section(scaled_line, half_w)
                    if part is not None:
                        stroke_parts.append(part)
                if stroke_parts:
                    final_cs = m3d.CrossSection.batch_boolean(
                        [final_cs, *stroke_parts], m3d.OpType.Add
                    )

        if final_cs.is_empty():
            raise ProValidationError("Resulting 2D outline geometry is empty.")

        # Normalize final bottom-left corner to (0, 0).
        fb = final_cs.bounds()
        final_cs = final_cs.translate((-fb[0], -fb[1]))
        return final_cs, inner_span_mm, warnings

    def _build_3d_manifold(self, final_cs: m3d.CrossSection, spec: LinePrintSpec) -> m3d.Manifold:
        wall_solid = final_cs.extrude(spec.height_mm)
        if spec.mount_style == MountStyle.CUTOUT:
            return wall_solid

        min_x, min_y, max_x, max_y = final_cs.bounds()
        margin = max(2.0, spec.wall_thickness_mm)

        if spec.mount_style == MountStyle.PLAQUE:
            plate_w = (max_x - min_x) + 2.0 * margin
            plate_h = (max_y - min_y) + 2.0 * margin
            backing_cs = m3d.CrossSection.square([plate_w, plate_h]).translate(
                (min_x - margin, min_y - margin)
            )
            backing_solid = backing_cs.extrude(spec.base_thickness_mm)
            raised_wall = wall_solid.translate((0.0, 0.0, spec.base_thickness_mm - 0.05))
            return backing_solid + raised_wall

        # MountStyle.STAND: flat pedestal along the bottom edge (min_y).
        pedestal_w = (max_x - min_x) + 2.0 * margin
        pedestal_depth = max(6.0, spec.wall_thickness_mm * 2.5, spec.height_mm * 0.4)
        overlap = min(0.5, spec.wall_thickness_mm * 0.25)
        pedestal_cs = m3d.CrossSection.square([pedestal_w, pedestal_depth]).translate(
            (min_x - margin, min_y - pedestal_depth + overlap)
        )
        pedestal_solid = pedestal_cs.extrude(spec.base_thickness_mm)
        return wall_solid + pedestal_solid

    def _make_preview_result(
        self,
        final_cs: m3d.CrossSection,
        inner_span_mm: float,
        warnings: list[str],
    ) -> LinePrintPreviewResult:
        components = final_cs.decompose()
        components.sort(key=lambda c: c.area(), reverse=True)
        island_count = len(components)
        has_floating_islands = island_count > 1
        out_warnings = list(warnings)
        if has_floating_islands:
            out_warnings.append(
                f"Detected {island_count} disconnected islands; detached parts will float "
                "unless bridged or mounted on a plaque/stand."
            )

        bounds = final_cs.bounds()
        outer_w = max(0.0, bounds[2] - bounds[0])
        outer_h = max(0.0, bounds[3] - bounds[1])
        svg = _render_preview_svg(components, bounds)
        return LinePrintPreviewResult(
            svg_content=svg,
            outer_width_mm=outer_w,
            outer_height_mm=outer_h,
            inner_span_mm=inner_span_mm,
            island_count=island_count,
            has_floating_islands=has_floating_islands,
            warnings=tuple(out_warnings),
        )
