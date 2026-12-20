"""Read-only bridge that exposes the Free submodule (`studio` package) to the Pro layer.

The Free checkout lives at `<pro root>/hunyuan3d-local-studio/` as a Git submodule and is
never modified from Pro. This module only adds its directory to ``sys.path`` so Pro can
import Free domain contracts and adapters without copying or forking them.
"""

from __future__ import annotations

import sys
from pathlib import Path

PRO_ROOT: Path = Path(__file__).resolve().parents[2]
FREE_SUBMODULE_DIR: Path = (PRO_ROOT / "hunyuan3d-local-studio").resolve()


def free_submodule_dir() -> Path:
    """Return the canonical Free submodule directory (read-only)."""
    return FREE_SUBMODULE_DIR


def ensure_free_submodule_on_path() -> Path:
    """Place the Free submodule directory on ``sys.path`` exactly once.

    Raises:
        FileNotFoundError: if the submodule is missing (clone without ``--recurse-submodules``).
    """
    submodule = free_submodule_dir()
    if not (submodule / "studio").is_dir():
        raise FileNotFoundError(
            f"Free submodule not found at '{submodule}'. "
            "Run `git submodule update --init --recursive` in the Pro repository."
        )
    submodule_str = str(submodule)
    if submodule_str not in sys.path:
        sys.path.insert(0, submodule_str)
    return submodule
