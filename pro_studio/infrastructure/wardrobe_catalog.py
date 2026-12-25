"""Filesystem catalog for modular B2 Phase 2 wardrobe, hair, and socket accessories.

Strictly host-side (zero bpy/torch/trimesh imports) with anti-traversal path guards.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable, Optional

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.humanoid_vos import (
    ALLOWED_ACCESSORY_EXTENSIONS,
    DEFAULT_HAIR_PRESET,
    DEFAULT_OUTFIT_PRESET,
    AccessoryPresetInfo,
    HumanoidSocket,
    WardrobePresetInfo,
    validate_preset_slug,
)

DEFAULT_WARDROBE_ROOT: Path = (Path(__file__).resolve().parents[2] / "assets" / "wardrobe").resolve()


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _load_pack_manifest(manifest_path: Path, expected_kind: str) -> Optional[WardrobePresetInfo]:
    if not manifest_path.is_file():
        return None
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    kind = str(payload.get("kind", expected_kind)).strip().lower()
    if kind != expected_kind:
        return None
    raw_id = payload.get("id") or manifest_path.parent.name
    pieces_raw = payload.get("pieces") or []
    piece_slots: list[str] = []
    has_loose = False
    for entry in pieces_raw:
        if isinstance(entry, dict):
            slot = str(entry.get("slot") or entry.get("id") or "").strip()
            if slot:
                piece_slots.append(slot)
            if bool(entry.get("loose_cloth", False)):
                has_loose = True
    try:
        return WardrobePresetInfo(
            id=str(raw_id),
            kind=expected_kind,
            label=str(payload.get("label") or raw_id),
            description=str(payload.get("description") or ""),
            pieces=tuple(piece_slots),
            has_loose_cloth=has_loose,
        )
    except ProValidationError:
        return None


class FilesystemWardrobeCatalog:
    """Discovers outfit/hair packs under ``assets/wardrobe/`` and validates accessory paths."""

    def __init__(
        self,
        wardrobe_dir: Optional[Path] = None,
        *,
        extra_allowed_accessory_roots: Iterable[Path] = (),
    ) -> None:
        self._root = Path(wardrobe_dir or DEFAULT_WARDROBE_ROOT).resolve()
        roots: list[Path] = [self._root]
        for extra in extra_allowed_accessory_roots:
            resolved = Path(extra).resolve()
            if resolved not in roots:
                roots.append(resolved)
        self._allowed_accessory_roots = tuple(roots)

    def wardrobe_root(self) -> Path:
        return self._root

    def list_outfits(self) -> tuple[WardrobePresetInfo, ...]:
        items: list[WardrobePresetInfo] = [
            WardrobePresetInfo(
                id=DEFAULT_OUTFIT_PRESET,
                kind="outfit",
                label="None (body only)",
                description="Phase 1 parametric body without clothing.",
                pieces=(),
                has_loose_cloth=False,
            )
        ]
        if not self._root.is_dir():
            return tuple(items)
        for child in sorted(self._root.iterdir()):
            if not child.is_dir() or child.name in ("hair", "accessories"):
                continue
            info = _load_pack_manifest(child / "manifest.json", "outfit")
            if info is not None and info.id != DEFAULT_OUTFIT_PRESET:
                items.append(info)
        return tuple(items)

    def list_hairs(self) -> tuple[WardrobePresetInfo, ...]:
        items: list[WardrobePresetInfo] = [
            WardrobePresetInfo(
                id=DEFAULT_HAIR_PRESET,
                kind="hair",
                label="None (no hair)",
                description="Bare scalp without modular hair.",
                pieces=(),
                has_loose_cloth=False,
            )
        ]
        hair_root = self._root / "hair"
        if not hair_root.is_dir():
            return tuple(items)
        for child in sorted(hair_root.iterdir()):
            if not child.is_dir():
                continue
            info = _load_pack_manifest(child / "manifest.json", "hair")
            if info is not None and info.id != DEFAULT_HAIR_PRESET:
                items.append(info)
        return tuple(items)

    def list_accessories(self) -> tuple[AccessoryPresetInfo, ...]:
        acc_dir = self._root / "accessories"
        manifest_path = acc_dir / "manifest.json"
        if not manifest_path.is_file():
            return ()
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return ()
        entries = payload.get("accessories") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            return ()
        items: list[AccessoryPresetInfo] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            mesh_rel = str(entry.get("mesh") or "").strip()
            if not mesh_rel or "/" in mesh_rel or "\\" in mesh_rel or ".." in mesh_rel:
                continue
            mesh_path = (acc_dir / mesh_rel).resolve()
            if not _is_within(mesh_path, acc_dir) or not mesh_path.is_file():
                continue
            try:
                items.append(
                    AccessoryPresetInfo(
                        id=str(entry.get("id") or mesh_path.stem),
                        label=str(entry.get("label") or mesh_path.stem),
                        default_socket=HumanoidSocket.parse(entry.get("default_socket", "head")),
                        path=mesh_path,
                    )
                )
            except ProValidationError:
                continue
        return tuple(items)

    def resolve_outfit_dir(self, preset_id: str) -> Optional[Path]:
        slug = validate_preset_slug("outfit_preset", preset_id)
        if slug == DEFAULT_OUTFIT_PRESET:
            return None
        candidate = (self._root / slug).resolve()
        if not _is_within(candidate, self._root) or not (candidate / "manifest.json").is_file():
            available = [o.id for o in self.list_outfits()]
            raise ProValidationError(
                f"Unknown outfit_preset '{slug}'. Available presets: {available}."
            )
        return candidate

    def resolve_hair_dir(self, preset_id: str) -> Optional[Path]:
        slug = validate_preset_slug("hair_preset", preset_id)
        if slug == DEFAULT_HAIR_PRESET:
            return None
        hair_root = (self._root / "hair").resolve()
        candidate = (hair_root / slug).resolve()
        if not _is_within(candidate, hair_root) or not (candidate / "manifest.json").is_file():
            available = [h.id for h in self.list_hairs()]
            raise ProValidationError(
                f"Unknown hair_preset '{slug}'. Available hair presets: {available}."
            )
        return candidate

    def resolve_accessory_path(self, raw_ref: str) -> Path:
        """Resolve either a built-in accessory ID or a safe file path inside allowed roots."""
        if not isinstance(raw_ref, str) or not raw_ref.strip():
            raise ProValidationError("Accessory reference must be a non-empty string.")
        cleaned = raw_ref.strip()

        # 1. Check built-in accessory ID match (e.g. "visor_helmet")
        by_id = {acc.id: acc.path for acc in self.list_accessories()}
        if cleaned.lower() in by_id:
            return by_id[cleaned.lower()]

        # 2. Check explicit/relative path restricted strictly to allowed roots
        if "\x00" in cleaned:
            raise ProValidationError("Invalid accessory path.")
        candidate = Path(cleaned)
        if not candidate.is_absolute():
            # Allow relative references inside wardrobe root or allowed roots (e.g. "accessories/visor_helmet.obj")
            found: Optional[Path] = None
            for root in self._allowed_accessory_roots:
                trial = (root / candidate).resolve()
                if _is_within(trial, root) and trial.is_file():
                    found = trial
                    break
            if found is None:
                raise ProValidationError(
                    f"Accessory '{cleaned}' was not found in built-in accessories or allowed asset folders."
                )
            resolved = found
        else:
            resolved = candidate.resolve()
            if not any(_is_within(resolved, root) for root in self._allowed_accessory_roots):
                raise ProValidationError(
                    f"Accessory path '{cleaned}' is outside allowed asset directories."
                )
            if not resolved.is_file():
                raise ProValidationError(f"Accessory file does not exist: '{cleaned}'.")

        if resolved.suffix.lower() not in ALLOWED_ACCESSORY_EXTENSIONS:
            allowed = sorted(ALLOWED_ACCESSORY_EXTENSIONS)
            raise ProValidationError(
                f"Accessory '{resolved.name}' must have one of extensions {allowed}."
            )
        return resolved


__all__ = ["DEFAULT_WARDROBE_ROOT", "FilesystemWardrobeCatalog"]
