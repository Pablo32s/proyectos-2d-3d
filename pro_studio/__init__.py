"""studio-3d-pro package.

Importing any ``pro_studio`` module bootstraps the read-only Free submodule
(``hunyuan3d-local-studio/``) onto ``sys.path`` so shared Free domain contracts and
adapters can be consumed via read-only imports. Nothing inside the submodule is
ever written from the Pro layer.
"""

from pro_studio.infrastructure.free_bridge import ensure_free_submodule_on_path

ensure_free_submodule_on_path()

__all__ = ["ensure_free_submodule_on_path"]
