"""UUID-safe filesystem repository for generated SVG assets."""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from pro_studio.domain.errors import ProValidationError

SVG_GEN_SUBDIR: str = "svg-gen"
PUBLIC_URL_PREFIX: str = "/pro-outputs/svg-gen"
DEFAULT_STEM: str = "icon"

_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
_UNSAFE_STEM_CHARS_RE = re.compile(r"[^A-Za-z0-9_-]+")
_MULTI_DASH_RE = re.compile(r"-{2,}")
_SAFE_SVG_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.svg$")
_MAX_STEM_LENGTH: int = 80


def _contains_traversal(value: str) -> bool:
    return (
        "\x00" in value
        or "/" in value
        or "\\" in value
        or ".." in value
    )


def sanitize_filename_stem(raw_name: str, default: str = DEFAULT_STEM) -> str:
    """Derive a safe, traversal-free filename stem from an arbitrary upload name."""
    if not isinstance(raw_name, str):
        return default
    cleaned_raw = raw_name.replace("\x00", "").replace("\\", "/").strip()
    basename = cleaned_raw.rsplit("/", 1)[-1]
    stem = Path(basename).stem if basename else ""
    if stem in ("", ".", ".."):
        return default
    sanitized = _UNSAFE_STEM_CHARS_RE.sub("-", stem)
    sanitized = _MULTI_DASH_RE.sub("-", sanitized).strip("-_")
    if not sanitized:
        return default
    return sanitized[:_MAX_STEM_LENGTH].rstrip("-_") or default


def _validate_asset_id(asset_id: str) -> str:
    if not isinstance(asset_id, str) or _contains_traversal(asset_id):
        raise ProValidationError("asset_id must be a valid canonical UUID.")
    normalized = asset_id.strip().lower()
    if not _UUID_RE.fullmatch(normalized):
        raise ProValidationError("asset_id must be a valid canonical UUID.")
    try:
        parsed = uuid.UUID(normalized)
    except ValueError as exc:
        raise ProValidationError("asset_id must be a valid canonical UUID.") from exc
    if str(parsed) != normalized:
        raise ProValidationError("asset_id must be a valid canonical UUID.")
    return normalized


def _validate_strict_stem(stem: str) -> str:
    if not isinstance(stem, str) or not stem.strip():
        raise ProValidationError("stem must be a non-empty string.")
    if _contains_traversal(stem) or stem.strip() in (".", ".."):
        raise ProValidationError("Invalid stem: path traversal is not allowed.")
    raw = stem.strip()
    if raw.lower().endswith(".svg"):
        raw = raw[:-4]
    sanitized = _UNSAFE_STEM_CHARS_RE.sub("-", raw)
    sanitized = _MULTI_DASH_RE.sub("-", sanitized).strip("-_")
    if not sanitized:
        raise ProValidationError("stem must contain at least one alphanumeric character.")
    return sanitized[:_MAX_STEM_LENGTH].rstrip("-_") or DEFAULT_STEM


def _validate_svg_filename(filename: str) -> str:
    if not isinstance(filename, str) or not filename.strip():
        raise ProValidationError("filename must be a non-empty string.")
    normalized = filename.strip()
    if _contains_traversal(normalized):
        raise ProValidationError("Invalid filename: path traversal is not allowed.")
    if not _SAFE_SVG_FILENAME_RE.fullmatch(normalized):
        raise ProValidationError("filename must be a safe .svg filename.")
    return normalized


class FilesystemSvgGenRepository:
    """Stores generated SVG files under ``<pro_output_dir>/svg-gen/<uuid>/<stem>.svg``."""

    def __init__(self, pro_output_dir: Path) -> None:
        self._pro_output_dir = Path(pro_output_dir).resolve()
        self._base_dir = (self._pro_output_dir / SVG_GEN_SUBDIR).resolve()

    @property
    def base_dir(self) -> Path:
        return self._base_dir

    def allocate_asset_id(self) -> str:
        return str(uuid.uuid4())

    def _resolve_asset_dir(self, asset_id: str) -> Path:
        valid_id = _validate_asset_id(asset_id)
        asset_dir = (self._base_dir / valid_id).resolve()
        try:
            asset_dir.relative_to(self._base_dir)
        except ValueError as exc:
            raise ProValidationError("Resolved asset directory escapes storage root.") from exc
        return asset_dir

    def _resolve_target_file(self, asset_id: str, filename: str) -> Path:
        asset_dir = self._resolve_asset_dir(asset_id)
        target = (asset_dir / filename).resolve()
        try:
            target.relative_to(asset_dir)
        except ValueError as exc:
            raise ProValidationError("Resolved SVG path escapes asset directory.") from exc
        return target

    def save_svg(
        self,
        asset_id: str,
        stem: str,
        svg_content: str,
    ) -> Path:
        if not isinstance(svg_content, str) or not svg_content.strip():
            raise ProValidationError("svg_content must be a non-empty string.")
        safe_stem = _validate_strict_stem(stem)
        filename = f"{safe_stem}.svg"
        target = self._resolve_target_file(asset_id, filename)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(svg_content, encoding="utf-8")
        return target

    def public_url(self, asset_id: str, filename: str) -> str:
        valid_id = _validate_asset_id(asset_id)
        valid_filename = _validate_svg_filename(filename)
        self._resolve_target_file(valid_id, valid_filename)
        return f"{PUBLIC_URL_PREFIX}/{valid_id}/{valid_filename}"


__all__ = [
    "DEFAULT_STEM",
    "PUBLIC_URL_PREFIX",
    "SVG_GEN_SUBDIR",
    "FilesystemSvgGenRepository",
    "sanitize_filename_stem",
]
