"""UUID-safe filesystem persistence for Pro game_creature assets (`outputs/pro/<uuid>/`)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from pro_studio.domain.errors import ProDomainError, ProValidationError
from studio.domain.value_objects import MeshFormat
from studio.infrastructure.retopo.mesh_exporter import export_polygonal_mesh

VIEW_SLOTS: tuple[str, ...] = ("front", "back", "left", "right")


class FilesystemGameAssetRepository:
    """Implements Pro's ``GameCreatureRepositoryPort`` with strict UUID and path validation."""

    def __init__(self, output_dir: Path) -> None:
        self._output_dir = Path(output_dir).resolve()
        self._output_dir.mkdir(parents=True, exist_ok=True)

    @property
    def output_dir(self) -> Path:
        return self._output_dir

    @staticmethod
    def _validate_uuid(asset_id: str) -> str:
        if (
            not isinstance(asset_id, str)
            or not asset_id
            or "/" in asset_id
            or "\\" in asset_id
            or ".." in asset_id
        ):
            raise ProValidationError("Invalid asset ID.")
        try:
            parsed = uuid.UUID(asset_id)
        except ValueError as exc:
            raise ProValidationError("Asset ID must be a valid UUID.") from exc
        return str(parsed)

    def allocate_asset_id(self) -> str:
        return str(uuid.uuid4())

    def prepare_asset_dir(self, asset_id: str) -> Path:
        uid = self._validate_uuid(asset_id)
        target = (self._output_dir / uid).resolve()
        if target.parent != self._output_dir:
            raise ProValidationError("Invalid asset directory.")
        target.mkdir(parents=True, exist_ok=True)
        return target

    def save_views(self, asset_id: str, bundle: Any) -> Path:
        uid = self._validate_uuid(asset_id)
        asset_dir = self.prepare_asset_dir(uid)
        for view in getattr(bundle, "views", ()) or ():
            slot = getattr(view.slot, "value", str(view.slot))
            if slot not in VIEW_SLOTS:
                continue
            view.image.convert("RGBA").save(
                asset_dir / f"{uid}_{slot}.png", format="PNG"
            )
        return asset_dir

    def view_image_path(self, asset_id: str, slot: str) -> Path:
        uid = self._validate_uuid(asset_id)
        if slot not in VIEW_SLOTS:
            raise ProValidationError(f"Unknown view slot '{slot}'.")
        return self.prepare_asset_dir(uid) / f"{uid}_{slot}.png"

    def save_high_poly(self, asset_id: str, mesh: Any) -> Path:
        uid = self._validate_uuid(asset_id)
        out_path = self.prepare_asset_dir(uid) / f"{uid}_highpoly.glb"
        try:
            data = mesh.export(file_type="glb")
        except Exception as exc:
            raise ProDomainError(f"High-poly GLB export failed: {type(exc).__name__}") from exc
        if isinstance(data, str):
            data = data.encode("utf-8")
        if not data:
            raise ProDomainError("High-poly GLB export produced no data.")
        out_path.write_bytes(data)
        return out_path

    def save_low_poly(self, asset_id: str, mesh: Any) -> Path:
        uid = self._validate_uuid(asset_id)
        out_path = self.prepare_asset_dir(uid) / f"{uid}_lowpoly.obj"
        try:
            # GAME_READY_SPEC §4: export the quad low-poly with crease_angle_deg = 180.0 (smooth normals).
            export_polygonal_mesh(
                mesh,
                out_path,
                MeshFormat.OBJ,
                feature_angle_deg=35.0,
                crease_angle_deg=180.0,
            )
        except Exception as exc:
            out_path.unlink(missing_ok=True)
            raise ProDomainError(f"Low-poly OBJ export failed: {type(exc).__name__}") from exc
        return out_path

    def public_url(self, asset_id: str, filename: str) -> str:
        uid = self._validate_uuid(asset_id)
        if (
            not isinstance(filename, str)
            or not filename
            or "/" in filename
            or "\\" in filename
            or ".." in filename
        ):
            raise ProValidationError("Invalid asset filename.")
        return f"/pro-outputs/{uid}/{filename}"
