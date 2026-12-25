"""SVG curve parser and binary raster logo contour extractor (CPU-only)."""

from __future__ import annotations

import io
import math
import re
from typing import Any
import xml.etree.ElementTree as ET

import cv2
import numpy as np
from PIL import Image, UnidentifiedImageError

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.line_print import LinePrintSpec

Point2D = tuple[float, float]
Ring2D = list[Point2D]
Matrix2D = tuple[float, float, float, float, float, float]

_IDENTITY: Matrix2D = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
_SVG_EXTENSIONS: frozenset[str] = frozenset({".svg"})
_RASTER_EXTENSIONS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp"})

_NUMBER_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_PATH_TOKEN_RE = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_TRANSFORM_RE = re.compile(r"([a-zA-Z]+)\s*\(([^)]*)\)")


def _local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1].lower()
    return tag.lower()


def _mat_mul(a: Matrix2D, b: Matrix2D) -> Matrix2D:
    return (
        a[0] * b[0] + a[2] * b[1],
        a[1] * b[0] + a[3] * b[1],
        a[0] * b[2] + a[2] * b[3],
        a[1] * b[2] + a[3] * b[3],
        a[0] * b[4] + a[2] * b[5] + a[4],
        a[1] * b[4] + a[3] * b[5] + a[5],
    )


def _apply_mat(mat: Matrix2D, x: float, y: float) -> Point2D:
    return (mat[0] * x + mat[2] * y + mat[4], mat[1] * x + mat[3] * y + mat[5])


def _parse_numbers(text: str | None) -> list[float]:
    if not text:
        return []
    return [float(m.group(0)) for m in _NUMBER_RE.finditer(text)]


def _parse_float_attr(elem: ET.Element, name: str, default: float = 0.0) -> float:
    raw = elem.attrib.get(name)
    if raw is None:
        return default
    cleaned = raw.strip()
    for suffix in ("px", "mm", "pt", "pc", "cm", "in"):
        if cleaned.lower().endswith(suffix):
            cleaned = cleaned[: -len(suffix)].strip()
            break
    try:
        value = float(cleaned)
    except ValueError:
        return default
    return value if math.isfinite(value) else default


def _parse_transform(transform_str: str | None) -> Matrix2D:
    if not transform_str:
        return _IDENTITY
    result = _IDENTITY
    for match in _TRANSFORM_RE.finditer(transform_str):
        kind = match.group(1).lower()
        args = _parse_numbers(match.group(2))
        mat = _IDENTITY
        if kind == "translate" and len(args) >= 1:
            tx = args[0]
            ty = args[1] if len(args) >= 2 else 0.0
            mat = (1.0, 0.0, 0.0, 1.0, tx, ty)
        elif kind == "scale" and len(args) >= 1:
            sx = args[0]
            sy = args[1] if len(args) >= 2 else sx
            mat = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif kind == "rotate" and len(args) >= 1:
            angle = math.radians(args[0])
            cos_a = math.cos(angle)
            sin_a = math.sin(angle)
            rot = (cos_a, sin_a, -sin_a, cos_a, 0.0, 0.0)
            if len(args) >= 3:
                cx, cy = args[1], args[2]
                mat = _mat_mul(
                    (1.0, 0.0, 0.0, 1.0, cx, cy),
                    _mat_mul(rot, (1.0, 0.0, 0.0, 1.0, -cx, -cy)),
                )
            else:
                mat = rot
        elif kind == "matrix" and len(args) == 6:
            mat = (args[0], args[1], args[2], args[3], args[4], args[5])
        elif kind == "skewx" and len(args) >= 1:
            mat = (1.0, 0.0, math.tan(math.radians(args[0])), 1.0, 0.0, 0.0)
        elif kind == "skewy" and len(args) >= 1:
            mat = (1.0, math.tan(math.radians(args[0])), 0.0, 1.0, 0.0, 0.0)
        result = _mat_mul(result, mat)
    return result


def _parse_style_dict(elem: ET.Element) -> dict[str, str]:
    styles: dict[str, str] = {}
    raw_style = elem.attrib.get("style", "")
    for part in raw_style.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            styles[k.strip().lower()] = v.strip().lower()
    return styles


def _effective_paint(elem: ET.Element, prop: str, inherited: dict[str, str]) -> str | None:
    styles = _parse_style_dict(elem)
    if prop in styles:
        return styles[prop]
    if prop in elem.attrib:
        return elem.attrib[prop].strip().lower()
    return inherited.get(prop)


def _sample_cubic(
    p0: Point2D, p1: Point2D, p2: Point2D, p3: Point2D, segments: int = 16
) -> list[Point2D]:
    pts: list[Point2D] = []
    for i in range(1, segments + 1):
        t = i / segments
        u = 1.0 - t
        x = (u**3) * p0[0] + 3 * (u**2) * t * p1[0] + 3 * u * (t**2) * p2[0] + (t**3) * p3[0]
        y = (u**3) * p0[1] + 3 * (u**2) * t * p1[1] + 3 * u * (t**2) * p2[1] + (t**3) * p3[1]
        pts.append((x, y))
    return pts


def _sample_quadratic(
    p0: Point2D, p1: Point2D, p2: Point2D, segments: int = 12
) -> list[Point2D]:
    pts: list[Point2D] = []
    for i in range(1, segments + 1):
        t = i / segments
        u = 1.0 - t
        x = (u**2) * p0[0] + 2 * u * t * p1[0] + (t**2) * p2[0]
        y = (u**2) * p0[1] + 2 * u * t * p1[1] + (t**2) * p2[1]
        pts.append((x, y))
    return pts


def _sample_arc(
    p0: Point2D,
    rx: float,
    ry: float,
    x_rot_deg: float,
    large_arc: bool,
    sweep: bool,
    p1: Point2D,
    segments: int = 24,
) -> list[Point2D]:
    if p0 == p1:
        return []
    rx = abs(rx)
    ry = abs(ry)
    if rx == 0.0 or ry == 0.0:
        return [p1]

    phi = math.radians(x_rot_deg % 360.0)
    cos_phi = math.cos(phi)
    sin_phi = math.sin(phi)

    dx2 = (p0[0] - p1[0]) / 2.0
    dy2 = (p0[1] - p1[1]) / 2.0
    x1p = cos_phi * dx2 + sin_phi * dy2
    y1p = -sin_phi * dx2 + cos_phi * dy2

    lam = (x1p**2) / (rx**2) + (y1p**2) / (ry**2)
    if lam > 1.0:
        scale = math.sqrt(lam)
        rx *= scale
        ry *= scale

    rx2 = rx * rx
    ry2 = ry * ry
    x1p2 = x1p * x1p
    y1p2 = y1p * y1p
    denom = rx2 * y1p2 + ry2 * x1p2
    if denom == 0.0:
        return [p1]
    num = max(0.0, rx2 * ry2 - denom)
    coef = math.sqrt(num / denom)
    if large_arc == sweep:
        coef = -coef

    cxp = coef * (rx * y1p / ry)
    cyp = coef * (-ry * x1p / rx)

    cx = cos_phi * cxp - sin_phi * cyp + (p0[0] + p1[0]) / 2.0
    cy = sin_phi * cxp + cos_phi * cyp + (p0[1] + p1[1]) / 2.0

    def _angle(ux: float, uy: float, vx: float, vy: float) -> float:
        dot = ux * vx + uy * vy
        mag = math.hypot(ux, uy) * math.hypot(vx, vy)
        if mag == 0.0:
            return 0.0
        cos_t = max(-1.0, min(1.0, dot / mag))
        ang = math.acos(cos_t)
        return -ang if (ux * vy - uy * vx) < 0.0 else ang

    theta1 = _angle(1.0, 0.0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dtheta = _angle(
        (x1p - cxp) / rx,
        (y1p - cyp) / ry,
        (-x1p - cxp) / rx,
        (-y1p - cyp) / ry,
    )
    if not sweep and dtheta > 0.0:
        dtheta -= 2.0 * math.pi
    elif sweep and dtheta < 0.0:
        dtheta += 2.0 * math.pi

    steps = max(4, int(math.ceil(abs(dtheta) / (math.pi / 2.0) * (segments / 4.0))))
    pts: list[Point2D] = []
    for i in range(1, steps + 1):
        theta = theta1 + dtheta * (i / steps)
        cos_t = math.cos(theta)
        sin_t = math.sin(theta)
        x = cos_phi * rx * cos_t - sin_phi * ry * sin_t + cx
        y = sin_phi * rx * cos_t + cos_phi * ry * sin_t + cy
        pts.append((x, y))
    return pts


def _parse_svg_path(d: str) -> list[tuple[Ring2D, bool]]:
    """Parse an SVG path `d` attribute into (points, is_closed) subpaths."""
    tokens = _PATH_TOKEN_RE.findall(d)
    subpaths: list[tuple[Ring2D, bool]] = []
    current: Ring2D = []
    cur: Point2D = (0.0, 0.0)
    start: Point2D = (0.0, 0.0)
    last_ctrl_cubic: Point2D | None = None
    last_ctrl_quad: Point2D | None = None
    cmd = ""
    i = 0
    n = len(tokens)

    def _is_cmd(tok: str) -> bool:
        return len(tok) == 1 and tok.isalpha()

    def _flush(closed: bool) -> None:
        nonlocal current
        if len(current) >= 2:
            subpaths.append((current, closed))
        current = []

    def _next_float() -> float:
        nonlocal i
        if i >= n or _is_cmd(tokens[i]):
            raise ProValidationError("Malformed SVG path data: unexpected end of command arguments.")
        val = float(tokens[i])
        i += 1
        return val

    while i < n:
        if _is_cmd(tokens[i]):
            cmd = tokens[i]
            i += 1
        elif not cmd:
            raise ProValidationError("Malformed SVG path data: missing initial command.")

        if cmd in ("Z", "z"):
            if current:
                _flush(True)
            cur = start
            last_ctrl_cubic = None
            last_ctrl_quad = None
            cmd = ""
            continue

        if cmd in ("M", "m"):
            if current:
                _flush(False)
            x, y = _next_float(), _next_float()
            if cmd == "m":
                x += cur[0]
                y += cur[1]
            cur = (x, y)
            start = cur
            current = [cur]
            last_ctrl_cubic = None
            last_ctrl_quad = None
            cmd = "L" if cmd == "M" else "l"
            continue

        if cmd in ("L", "l"):
            x, y = _next_float(), _next_float()
            if cmd == "l":
                x += cur[0]
                y += cur[1]
            cur = (x, y)
            current.append(cur)
            last_ctrl_cubic = None
            last_ctrl_quad = None
        elif cmd in ("H", "h"):
            x = _next_float()
            if cmd == "h":
                x += cur[0]
            cur = (x, cur[1])
            current.append(cur)
            last_ctrl_cubic = None
            last_ctrl_quad = None
        elif cmd in ("V", "v"):
            y = _next_float()
            if cmd == "v":
                y += cur[1]
            cur = (cur[0], y)
            current.append(cur)
            last_ctrl_cubic = None
            last_ctrl_quad = None
        elif cmd in ("C", "c"):
            x1, y1 = _next_float(), _next_float()
            x2, y2 = _next_float(), _next_float()
            x, y = _next_float(), _next_float()
            if cmd == "c":
                x1 += cur[0]
                y1 += cur[1]
                x2 += cur[0]
                y2 += cur[1]
                x += cur[0]
                y += cur[1]
            p1, p2, p3 = (x1, y1), (x2, y2), (x, y)
            current.extend(_sample_cubic(cur, p1, p2, p3))
            cur = p3
            last_ctrl_cubic = p2
            last_ctrl_quad = None
        elif cmd in ("S", "s"):
            x2, y2 = _next_float(), _next_float()
            x, y = _next_float(), _next_float()
            if cmd == "s":
                x2 += cur[0]
                y2 += cur[1]
                x += cur[0]
                y += cur[1]
            if last_ctrl_cubic is not None:
                p1 = (2 * cur[0] - last_ctrl_cubic[0], 2 * cur[1] - last_ctrl_cubic[1])
            else:
                p1 = cur
            p2, p3 = (x2, y2), (x, y)
            current.extend(_sample_cubic(cur, p1, p2, p3))
            cur = p3
            last_ctrl_cubic = p2
            last_ctrl_quad = None
        elif cmd in ("Q", "q"):
            x1, y1 = _next_float(), _next_float()
            x, y = _next_float(), _next_float()
            if cmd == "q":
                x1 += cur[0]
                y1 += cur[1]
                x += cur[0]
                y += cur[1]
            p1, p2 = (x1, y1), (x, y)
            current.extend(_sample_quadratic(cur, p1, p2))
            cur = p2
            last_ctrl_quad = p1
            last_ctrl_cubic = None
        elif cmd in ("T", "t"):
            x, y = _next_float(), _next_float()
            if cmd == "t":
                x += cur[0]
                y += cur[1]
            if last_ctrl_quad is not None:
                p1 = (2 * cur[0] - last_ctrl_quad[0], 2 * cur[1] - last_ctrl_quad[1])
            else:
                p1 = cur
            p2 = (x, y)
            current.extend(_sample_quadratic(cur, p1, p2))
            cur = p2
            last_ctrl_quad = p1
            last_ctrl_cubic = None
        elif cmd in ("A", "a"):
            rx = _next_float()
            ry = _next_float()
            x_rot = _next_float()
            large_arc = _next_float() != 0.0
            sweep = _next_float() != 0.0
            x, y = _next_float(), _next_float()
            if cmd == "a":
                x += cur[0]
                y += cur[1]
            target = (x, y)
            current.extend(_sample_arc(cur, rx, ry, x_rot, large_arc, sweep, target))
            cur = target
            last_ctrl_cubic = None
            last_ctrl_quad = None
        else:
            raise ProValidationError(f"Unsupported SVG path command: '{cmd}'.")

    if current:
        _flush(False)
    return subpaths


def _dedupe_ring(points: Ring2D, closed: bool) -> Ring2D:
    cleaned: Ring2D = []
    for pt in points:
        if not cleaned or math.hypot(pt[0] - cleaned[-1][0], pt[1] - cleaned[-1][1]) > 1e-6:
            cleaned.append((float(pt[0]), float(pt[1])))
    if closed and len(cleaned) >= 2:
        if math.hypot(cleaned[0][0] - cleaned[-1][0], cleaned[0][1] - cleaned[-1][1]) <= 1e-6:
            cleaned.pop()
    return cleaned


def _bounds_of_geometry(polygons: list[Ring2D], polylines: list[Ring2D]) -> tuple[float, float, float, float]:
    xs: list[float] = []
    ys: list[float] = []
    for group in (polygons, polylines):
        for ring in group:
            for x, y in ring:
                xs.append(x)
                ys.append(y)
    if not xs or not ys:
        raise ProValidationError("No drawable 2D contours found in input.")
    return (min(xs), min(ys), max(xs), max(ys))


def _flip_y(rings: list[Ring2D], max_y: float) -> list[Ring2D]:
    return [[(x, max_y - y) for x, y in ring] for ring in rings]


def _is_svg_input(raw_bytes: bytes, filename: str) -> bool:
    ext = ""
    if "." in filename:
        ext = "." + filename.rsplit(".", 1)[1].lower()
    if ext in _SVG_EXTENSIONS:
        return True
    head = raw_bytes[:512].lstrip().lower()
    return head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in raw_bytes[:2048].lower())


class SvgContourLoader:
    """Extracts normalized Y-up 2D polygons/polylines from SVG or binary PNG/JPG logos."""

    def extract(
        self,
        raw_bytes: bytes,
        *,
        filename: str,
        spec: LinePrintSpec,
    ) -> dict[str, Any]:
        del spec  # Extraction preserves full source resolution; scaling/simplifying runs in mm.
        if not raw_bytes:
            raise ProValidationError("Input file is empty.")
        if _is_svg_input(raw_bytes, filename):
            return self._extract_svg(raw_bytes)
        ext = ""
        if "." in filename:
            ext = "." + filename.rsplit(".", 1)[1].lower()
        if ext and ext not in _RASTER_EXTENSIONS:
            raise ProValidationError(
                f"Unsupported file format '{ext}'. Allowed: SVG, PNG, JPG, JPEG, WebP, BMP."
            )
        return self._extract_raster(raw_bytes)

    def _extract_svg(self, raw_bytes: bytes) -> dict[str, Any]:
        text = raw_bytes.decode("utf-8", errors="replace")
        lower_text = text.lower()
        if "<!doctype" in lower_text or "<!entity" in lower_text:
            raise ProValidationError("SVG DTD/entity declarations are not allowed.")
        try:
            root = ET.fromstring(text)
        except ET.ParseError as exc:
            raise ProValidationError(f"Invalid SVG XML: {exc}") from exc

        if _local_tag(root.tag) != "svg":
            raise ProValidationError("Uploaded XML is not an <svg> document.")

        polygons: list[Ring2D] = []
        polylines: list[Ring2D] = []

        def _visit(elem: ET.Element, parent_mat: Matrix2D, parent_paint: dict[str, str]) -> None:
            tag = _local_tag(elem.tag)
            if tag in ("defs", "clippath", "mask", "title", "desc", "metadata", "style"):
                return
            mat = _mat_mul(parent_mat, _parse_transform(elem.attrib.get("transform")))
            paint = dict(parent_paint)
            for prop in ("fill", "stroke", "fill-rule"):
                val = _effective_paint(elem, prop, parent_paint)
                if val is not None:
                    paint[prop] = val

            fill_val = paint.get("fill", "#000000")
            stroke_val = paint.get("stroke", "none")
            is_stroke_only = fill_val == "none" and stroke_val not in ("none", "")

            if tag in ("svg", "g", "a"):
                for child in elem:
                    _visit(child, mat, paint)
                return

            if tag == "rect":
                x = _parse_float_attr(elem, "x")
                y = _parse_float_attr(elem, "y")
                w = _parse_float_attr(elem, "width")
                h = _parse_float_attr(elem, "height")
                if w > 0.0 and h > 0.0:
                    ring = [
                        _apply_mat(mat, x, y),
                        _apply_mat(mat, x + w, y),
                        _apply_mat(mat, x + w, y + h),
                        _apply_mat(mat, x, y + h),
                    ]
                    if is_stroke_only:
                        polylines.append(ring + [ring[0]])
                    else:
                        polygons.append(ring)
            elif tag == "circle":
                cx = _parse_float_attr(elem, "cx")
                cy = _parse_float_attr(elem, "cy")
                r = _parse_float_attr(elem, "r")
                if r > 0.0:
                    steps = 64
                    ring = [
                        _apply_mat(
                            mat,
                            cx + r * math.cos(2.0 * math.pi * k / steps),
                            cy + r * math.sin(2.0 * math.pi * k / steps),
                        )
                        for k in range(steps)
                    ]
                    if is_stroke_only:
                        polylines.append(ring + [ring[0]])
                    else:
                        polygons.append(ring)
            elif tag == "ellipse":
                cx = _parse_float_attr(elem, "cx")
                cy = _parse_float_attr(elem, "cy")
                rx = _parse_float_attr(elem, "rx")
                ry = _parse_float_attr(elem, "ry")
                if rx > 0.0 and ry > 0.0:
                    steps = 64
                    ring = [
                        _apply_mat(
                            mat,
                            cx + rx * math.cos(2.0 * math.pi * k / steps),
                            cy + ry * math.sin(2.0 * math.pi * k / steps),
                        )
                        for k in range(steps)
                    ]
                    if is_stroke_only:
                        polylines.append(ring + [ring[0]])
                    else:
                        polygons.append(ring)
            elif tag == "polygon":
                nums = _parse_numbers(elem.attrib.get("points"))
                if len(nums) >= 6:
                    ring = _dedupe_ring(
                        [
                            _apply_mat(mat, nums[k], nums[k + 1])
                            for k in range(0, len(nums) - 1, 2)
                        ],
                        closed=True,
                    )
                    if len(ring) >= 3:
                        if is_stroke_only:
                            polylines.append(ring + [ring[0]])
                        else:
                            polygons.append(ring)
            elif tag == "polyline":
                nums = _parse_numbers(elem.attrib.get("points"))
                if len(nums) >= 4:
                    line = _dedupe_ring(
                        [
                            _apply_mat(mat, nums[k], nums[k + 1])
                            for k in range(0, len(nums) - 1, 2)
                        ],
                        closed=False,
                    )
                    if len(line) >= 2:
                        polylines.append(line)
            elif tag == "line":
                p1 = _apply_mat(mat, _parse_float_attr(elem, "x1"), _parse_float_attr(elem, "y1"))
                p2 = _apply_mat(mat, _parse_float_attr(elem, "x2"), _parse_float_attr(elem, "y2"))
                if p1 != p2:
                    polylines.append([p1, p2])
            elif tag == "path":
                d = elem.attrib.get("d", "")
                if d.strip():
                    for pts, closed in _parse_svg_path(d):
                        transformed = [_apply_mat(mat, px, py) for px, py in pts]
                        cleaned = _dedupe_ring(transformed, closed=closed)
                        if is_stroke_only or not closed:
                            if closed and len(cleaned) >= 3:
                                polylines.append(cleaned + [cleaned[0]])
                            elif len(cleaned) >= 2:
                                polylines.append(cleaned)
                        elif len(cleaned) >= 3:
                            polygons.append(cleaned)

        _visit(root, _IDENTITY, {})
        _, _, _, max_y = _bounds_of_geometry(polygons, polylines)
        yup_polygons = _flip_y(polygons, max_y)
        yup_polylines = _flip_y(polylines, max_y)
        bounds = _bounds_of_geometry(yup_polygons, yup_polylines)
        return {
            "polygons": yup_polygons,
            "polylines": yup_polylines,
            "fill_rule": "even_odd",
            "source_bounds": bounds,
            "warnings": (),
        }

    def _extract_raster(self, raw_bytes: bytes) -> dict[str, Any]:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                rgba = np.array(img.convert("RGBA"), dtype=np.uint8)
        except (UnidentifiedImageError, OSError) as exc:
            raise ProValidationError(f"Invalid image file: {exc}") from exc

        if rgba.shape[0] < 2 or rgba.shape[1] < 2:
            raise ProValidationError("Image dimensions are too small.")

        alpha = rgba[:, :, 3]
        if int(alpha.min()) < 250:
            mask = (alpha >= 128).astype(np.uint8) * 255
        else:
            rgb = rgba[:, :, :3]
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            border_pixels = np.concatenate(
                [binary[0, :], binary[-1, :], binary[:, 0], binary[:, -1]]
            )
            if float(border_pixels.mean()) >= 127.5:
                mask = cv2.bitwise_not(binary)
            else:
                mask = binary

        contours, _ = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        polygons: list[Ring2D] = []
        height = float(mask.shape[0])
        for contour in contours:
            if abs(cv2.contourArea(contour)) < 4.0:
                continue
            ring = [(float(pt[0][0]), height - float(pt[0][1])) for pt in contour]
            cleaned = _dedupe_ring(ring, closed=True)
            if len(cleaned) >= 3:
                polygons.append(cleaned)

        bounds = _bounds_of_geometry(polygons, [])
        return {
            "polygons": polygons,
            "polylines": [],
            "fill_rule": "even_odd",
            "source_bounds": bounds,
            "warnings": (),
        }
