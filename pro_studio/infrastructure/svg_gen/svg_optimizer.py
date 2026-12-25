"""Pure-Python SVG geometry scaling, rounding, and compact XML serialization."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence
from xml.sax.saxutils import quoteattr

from pro_studio.domain.svg_gen import SvgGenConfig, SvgMode, SvgViewBoxPreset

Point = tuple[float, float]
Contour = tuple[Point, ...]

_SVG_NS = "http://www.w3.org/2000/svg"
_DEFAULT_MONO_COLOR = "#000000"


@dataclass(frozen=True)
class SvgPathData:
    """Intermediate vector path representation in source pixel coordinates."""

    contours: tuple[Contour, ...]
    closed: bool = True
    fill: str | None = None
    fill_rule: str | None = None
    stroke: str | None = None
    stroke_width: float | None = None
    stroke_linecap: str | None = None
    stroke_linejoin: str | None = None
    group_id: int | None = None
    group_fill: str | None = None


@dataclass(frozen=True)
class OptimizedSvg:
    """Serialized, web-ready SVG markup and basic output metrics."""

    svg_content: str
    viewbox: str
    path_count: int
    byte_size: int


def _format_num(value: float, precision: int) -> str:
    rounded = round(value, precision)
    if rounded == 0.0:
        return "0"
    if precision == 0:
        return str(int(rounded))
    text = f"{rounded:.{precision}f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def resolve_viewbox_dimensions(
    src_width: int,
    src_height: int,
    preset: SvgViewBoxPreset,
) -> tuple[float, float]:
    """Return target (width, height) viewBox dimensions for a preset."""
    if preset == SvgViewBoxPreset.ICON_24:
        return (24.0, 24.0)
    if preset == SvgViewBoxPreset.ICON_32:
        return (32.0, 32.0)
    if preset == SvgViewBoxPreset.ICON_64:
        return (64.0, 64.0)
    return (float(max(1, src_width)), float(max(1, src_height)))


def _compute_bounds(paths: Sequence[SvgPathData]) -> tuple[float, float, float, float] | None:
    min_x = math.inf
    min_y = math.inf
    max_x = -math.inf
    max_y = -math.inf
    found = False
    for path in paths:
        for contour in path.contours:
            for x, y in contour:
                found = True
                if x < min_x:
                    min_x = x
                if y < min_y:
                    min_y = y
                if x > max_x:
                    max_x = x
                if y > max_y:
                    max_y = y
    if not found:
        return None
    return (min_x, min_y, max_x, max_y)


def _compute_transform(
    bounds: tuple[float, float, float, float] | None,
    src_width: int,
    src_height: int,
    target_w: float,
    target_h: float,
    preset: SvgViewBoxPreset,
    padding: float,
) -> tuple[float, float, float]:
    if preset == SvgViewBoxPreset.ORIGINAL:
        return (1.0, 0.0, 0.0)

    if bounds is None:
        return (1.0, 0.0, 0.0)

    min_x, min_y, max_x, max_y = bounds
    bw = max(max_x - min_x, 1e-6)
    bh = max(max_y - min_y, 1e-6)

    safe_pad = min(max(0.0, padding), min(target_w, target_h) * 0.25)
    avail_w = max(1e-6, target_w - 2.0 * safe_pad)
    avail_h = max(1e-6, target_h - 2.0 * safe_pad)

    scale = min(avail_w / bw, avail_h / bh)
    tx = (target_w - bw * scale) * 0.5 - min_x * scale
    ty = (target_h - bh * scale) * 0.5 - min_y * scale
    return (scale, tx, ty)


def _build_path_d(
    contours: Sequence[Contour],
    scale: float,
    tx: float,
    ty: float,
    precision: int,
    closed: bool,
) -> str:
    min_points = 3 if closed else 2
    segments: list[str] = []
    for contour in contours:
        if len(contour) < min_points:
            continue
        formatted: list[tuple[str, str]] = []
        for x, y in contour:
            px = _format_num(x * scale + tx, precision)
            py = _format_num(y * scale + ty, precision)
            if not formatted or formatted[-1] != (px, py):
                formatted.append((px, py))
        if closed and len(formatted) > 1 and formatted[-1] == formatted[0]:
            formatted.pop()
        if len(formatted) < min_points:
            continue
        cmds = [f"M{formatted[0][0]} {formatted[0][1]}"]
        cmds.extend(f"L{px} {py}" for px, py in formatted[1:])
        if closed:
            cmds.append("Z")
        segments.append("".join(cmds))
    return "".join(segments)


def _render_path_element(
    path: SvgPathData,
    d_attr: str,
    config: SvgGenConfig,
) -> str:
    attrs: list[str] = []
    if path.group_id is None:
        if config.mode == SvgMode.MONO_ICON:
            fill_value = (
                "currentColor"
                if config.use_current_color
                else (path.fill or _DEFAULT_MONO_COLOR)
            )
            attrs.append(f"fill={quoteattr(fill_value)}")
        elif config.mode == SvgMode.OUTLINE:
            attrs.append('fill="none"')
            stroke_value = (
                "currentColor"
                if config.use_current_color
                else (path.stroke or _DEFAULT_MONO_COLOR)
            )
            attrs.append(f"stroke={quoteattr(stroke_value)}")
            stroke_width = (
                path.stroke_width
                if path.stroke_width is not None
                else config.stroke_width
            )
            attrs.append(f"stroke-width={quoteattr(_format_num(stroke_width, 2))}")
            attrs.append(f"stroke-linecap={quoteattr(path.stroke_linecap or 'round')}")
            attrs.append(f"stroke-linejoin={quoteattr(path.stroke_linejoin or 'round')}")
        elif path.fill is not None:
            attrs.append(f"fill={quoteattr(path.fill)}")

    if path.fill_rule:
        attrs.append(f"fill-rule={quoteattr(path.fill_rule)}")
    attrs.append(f"d={quoteattr(d_attr)}")
    return f"<path {' '.join(attrs)}/>"


class SvgOptimizer:
    """Normalizes vector geometry into a target viewBox and emits compact SVG XML."""

    def optimize(
        self,
        paths: Sequence[SvgPathData],
        src_width: int,
        src_height: int,
        config: SvgGenConfig,
    ) -> OptimizedSvg:
        """Transform contours, apply color policy, and serialize valid SVG markup."""
        target_w, target_h = resolve_viewbox_dimensions(
            src_width,
            src_height,
            config.viewbox_preset,
        )
        viewbox = f"0 0 {_format_num(target_w, 2)} {_format_num(target_h, 2)}"
        padding = config.stroke_width * 0.5 if config.mode == SvgMode.OUTLINE else 0.0
        bounds = _compute_bounds(paths)
        scale, tx, ty = _compute_transform(
            bounds=bounds,
            src_width=src_width,
            src_height=src_height,
            target_w=target_w,
            target_h=target_h,
            preset=config.viewbox_preset,
            padding=padding,
        )

        body_parts: list[str] = []
        path_count = 0

        if config.mode == SvgMode.MULTICOLOR:
            grouped: dict[int, tuple[str, list[str]]] = {}
            group_order: list[int] = []
            for path in paths:
                d_attr = _build_path_d(
                    path.contours,
                    scale,
                    tx,
                    ty,
                    config.precision,
                    closed=path.closed,
                )
                if not d_attr:
                    continue
                path_count += 1
                path_el = _render_path_element(path, d_attr, config)
                if path.group_id is None:
                    body_parts.append(path_el)
                    continue
                if path.group_id not in grouped:
                    grouped[path.group_id] = (
                        path.group_fill or _DEFAULT_MONO_COLOR,
                        [],
                    )
                    group_order.append(path.group_id)
                grouped[path.group_id][1].append(path_el)

            for gid in group_order:
                gfill, gpaths = grouped[gid]
                inner = "".join(gpaths)
                body_parts.append(
                    f'<g data-color-id="{gid}" fill={quoteattr(gfill)}>{inner}</g>'
                )
        else:
            for path in paths:
                d_attr = _build_path_d(
                    path.contours,
                    scale,
                    tx,
                    ty,
                    config.precision,
                    closed=path.closed,
                )
                if not d_attr:
                    continue
                path_count += 1
                body_parts.append(_render_path_element(path, d_attr, config))

        svg_content = (
            f'<svg xmlns="{_SVG_NS}" viewBox={quoteattr(viewbox)}>'
            f"{''.join(body_parts)}"
            "</svg>"
        )
        byte_size = len(svg_content.encode("utf-8"))
        return OptimizedSvg(
            svg_content=svg_content,
            viewbox=viewbox,
            path_count=path_count,
            byte_size=byte_size,
        )
