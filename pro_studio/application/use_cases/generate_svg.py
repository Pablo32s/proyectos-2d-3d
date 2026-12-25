"""Use case for standalone raster-to-SVG vectorization and persistence."""

from __future__ import annotations

import re
from pathlib import Path

from pro_studio.application.svg_gen_dtos import GenerateSvgCommand
from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.svg_gen import SvgGenResult
from pro_studio.domain.svg_gen_ports import SvgGenRepositoryPort, SvgVectorizerPort

_UNSAFE_STEM_CHARS_RE = re.compile(r"[^A-Za-z0-9_-]+")
_MULTI_DASH_RE = re.compile(r"-{2,}")
_DEFAULT_STEM = "icon"
_MAX_STEM_LENGTH = 80


def _sanitize_source_stem(raw_name: str) -> str:
    if not isinstance(raw_name, str):
        return _DEFAULT_STEM
    cleaned = raw_name.replace("\x00", "").replace("\\", "/").strip()
    basename = cleaned.rsplit("/", 1)[-1]
    stem = Path(basename).stem if basename else ""
    if stem in ("", ".", ".."):
        return _DEFAULT_STEM
    sanitized = _UNSAFE_STEM_CHARS_RE.sub("-", stem)
    sanitized = _MULTI_DASH_RE.sub("-", sanitized).strip("-_")
    if not sanitized:
        return _DEFAULT_STEM
    return sanitized[:_MAX_STEM_LENGTH].rstrip("-_") or _DEFAULT_STEM


class GenerateSvgUseCase:
    """Orchestrates raster vectorization and UUID-safe SVG storage."""

    def __init__(
        self,
        *,
        vectorizer: SvgVectorizerPort,
        repository: SvgGenRepositoryPort,
    ) -> None:
        self._vectorizer = vectorizer
        self._repository = repository

    def execute(self, cmd: GenerateSvgCommand) -> SvgGenResult:
        if not isinstance(cmd.image_bytes, (bytes, bytearray)) or not cmd.image_bytes:
            raise ProValidationError("Uploaded image file is empty.")

        raw_bytes = bytes(cmd.image_bytes)
        vectorized = self._vectorizer.vectorize(raw_bytes, cmd.config)

        stem = _sanitize_source_stem(cmd.source_filename)
        asset_id = self._repository.allocate_asset_id()
        saved_path = self._repository.save_svg(
            asset_id,
            stem,
            vectorized.svg_content,
        )
        filename = saved_path.name
        svg_url = self._repository.public_url(asset_id, filename)

        return SvgGenResult(
            asset_id=asset_id,
            filename=filename,
            svg_content=vectorized.svg_content,
            svg_url=svg_url,
            viewbox=vectorized.viewbox,
            path_count=vectorized.path_count,
            byte_size=vectorized.byte_size,
            mode=vectorized.mode,
            detected_colors=vectorized.detected_colors,
            backend_used=vectorized.backend_used,
            warning=vectorized.warning,
        )


__all__ = ["GenerateSvgUseCase"]
