"""Read-only access to the Free submodule's HTML renderer (served by the Pro shell at /free)."""

from __future__ import annotations

from pathlib import Path


def render_free_ui_html(output_dir: Path) -> str:
    """Render the Free studio index.html (inline CSS/JS) without touching the submodule."""
    try:
        from studio.infrastructure.web.api import _render_index_html
    except ImportError as exc:  # pragma: no cover - defensive against Free refactors
        raise RuntimeError(
            "Free UI renderer is unavailable; run `git submodule update --init --recursive`."
        ) from exc
    return _render_index_html(Path(output_dir))
