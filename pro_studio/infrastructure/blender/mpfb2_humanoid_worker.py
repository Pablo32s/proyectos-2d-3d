#!/usr/bin/env python3
"""Headless Blender 5.2 worker for B2 modular humanoids (Phase 1 + Phase 2 MPFB2).

Runs strictly inside Blender's Python runtime without ``--factory-startup`` so the
installed ``bl_ext.blender_org.mpfb`` extension is discovered and loaded cleanly.

Orchestrates the Anti-Monolith pipeline under ``pro_studio/infrastructure/blender_humanoid/``:
  1. ``body_builder``     -> MPFB2 basemesh + neutral Surface Deform cage
  2. ``wardrobe_fitter``  -> modular wardrobe/hair packs (Surface Deform + cloth_pin + RGB Color ID)
  3. ``body_builder`` + ``wardrobe_fitter`` -> MPFB2 built-in rig + Data Transfer (POLYINTERP_NEAREST)
  4. ``export_humanoid``  -> shape-key bake, Hide helpers, custom-shape/orphan cleanup
  5. ``export_humanoid``  -> metric normalization (Z=0), bone socket accessories, weight clamping, GLB/FBX export

Exit codes:
  0  Success (exports + metrics JSON written).
  1  Generation / normalization / export error.
  2  MPFB2 extension is unavailable or could not be enabled.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

# Ensure repo root is importable inside Blender's embedded Python runtime.
_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import addon_utils  # noqa: E402
import bpy  # noqa: E402

from pro_studio.infrastructure.blender_humanoid.body_builder import (  # noqa: E402
    attach_builtin_rig,
    build_body_and_deform_cage,
)
from pro_studio.infrastructure.blender_humanoid.export_humanoid import (  # noqa: E402
    apply_hide_helpers_modifier,
    attach_socket_accessories,
    bake_shape_keys,
    cleanup_custom_bone_shapes,
    enforce_game_ready_weights,
    export_fbx,
    export_glb,
    mesh_counts,
    normalize_rigged_objects_to_height,
    purge_orphan_collections_and_data,
    validate_gltf_materials,
)
from pro_studio.infrastructure.blender_humanoid.wardrobe_fitter import (  # noqa: E402
    load_and_fit_wardrobe,
    transfer_rig_weights_to_wardrobe,
)

MPFB_ADDON_ID = "bl_ext.blender_org.mpfb"
EXIT_MPFB_UNAVAILABLE = 2


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate a modular humanoid with MPFB2.")
    parser.add_argument("--config", required=True, help="Path to input JSON configuration.")
    parser.add_argument("--out-dir", required=True, help="Output directory for exported files.")
    parser.add_argument("--metrics", required=True, help="Path to output metrics JSON.")
    raw = argv[argv.index("--") + 1 :] if "--" in argv else argv
    return parser.parse_args(raw)


def _ensure_mpfb2_enabled() -> None:
    try:
        _loaded, enabled = addon_utils.check(MPFB_ADDON_ID)
        if not enabled:
            result = addon_utils.enable(MPFB_ADDON_ID, default_set=False, persistent=False)
            if result is None:
                raise RuntimeError(f"addon_utils.enable('{MPFB_ADDON_ID}') returned None.")
    except Exception as exc:
        print(f"MPFB2 extension '{MPFB_ADDON_ID}' is unavailable: {exc}", file=sys.stderr)
        raise SystemExit(EXIT_MPFB_UNAVAILABLE) from exc


def _run(config: dict[str, Any], out_dir: Path, metrics_path: Path) -> None:
    _ensure_mpfb2_enabled()

    from bl_ext.blender_org.mpfb.services.humanservice import HumanService
    from bl_ext.blender_org.mpfb.services.targetservice import TargetService

    target_height_m = float(config["height_m"])
    rig_type = str(config.get("rig_type", "none")).strip().lower()
    export_fbx_flag = bool(config.get("export_fbx", False))
    outfit_preset = str(config.get("outfit_preset", "none")).strip().lower() or "none"
    hair_preset = str(config.get("hair_preset", "none")).strip().lower() or "none"
    team_colors = dict(config.get("team_colors") or {})
    bake_team_colors = bool(team_colors.get("bake_team_colors", False))
    socket_accessories = dict(config.get("socket_accessories") or {})
    wardrobe_root = Path(
        config.get("wardrobe_root") or (_REPO_ROOT / "assets" / "wardrobe")
    ).resolve()

    need_wardrobe = outfit_preset != "none" or hair_preset != "none"
    warnings: list[str] = []

    with tempfile.TemporaryDirectory(prefix="mpfb2_textures_") as tex_tmp:
        tex_work_dir = Path(tex_tmp)

        # Stage 1: Parametric body + neutral Surface Deform cage (when wardrobe/hair requested)
        basemesh, deform_cage = build_body_and_deform_cage(
            config,
            HumanService,
            TargetService,
            need_deform_cage=need_wardrobe,
        )

        # Stage 2: Fit modular wardrobe/hair via Surface Deform + cloth_pin + RGB Color ID material
        extra_meshes, wardrobe_pieces, cloth_pin_meshes, fit_warnings = load_and_fit_wardrobe(
            deform_cage,
            outfit_preset=outfit_preset,
            hair_preset=hair_preset,
            team_colors=team_colors,
            wardrobe_root=wardrobe_root,
            work_dir=tex_work_dir,
        )
        warnings.extend(fit_warnings)

        # Stage 3: Attach MPFB2 built-in rig while helpers are active, bake body & hide helpers,
        # then transfer deform weights via Data Transfer (POLYINTERP_NEAREST) to wardrobe/hair.
        armature = attach_builtin_rig(basemesh, rig_type, HumanService)

        for mesh_obj in [basemesh, *extra_meshes]:
            bake_shape_keys(mesh_obj)
        apply_hide_helpers_modifier(basemesh)

        warnings.extend(transfer_rig_weights_to_wardrobe(basemesh, extra_meshes, armature))

        # Stage 4: Clean up custom bone shapes and unused helper/orphan datablocks
        kept_objects: set[bpy.types.Object] = {basemesh, *extra_meshes}
        if armature is not None:
            kept_objects.add(armature)
        cleanup_custom_bone_shapes(armature, kept_objects)
        purge_orphan_collections_and_data(kept_objects)
        bpy.context.view_layer.update()

        # Stage 5: Normalize height/Z=0 with identity transforms, attach socket accessories,
        # clamp deform weights, validate glTF materials, and export GLB (+ optional FBX).
        final_height_m = normalize_rigged_objects_to_height(
            basemesh, extra_meshes, armature, target_height_m
        )

        socket_objs, attached_sockets, socket_warnings = attach_socket_accessories(
            armature,
            socket_accessories,
            rig_type=rig_type,
            target_height_m=final_height_m,
            wardrobe_root=wardrobe_root,
        )
        warnings.extend(socket_warnings)

        all_meshes = [basemesh, *extra_meshes, *socket_objs]
        warnings.extend(enforce_game_ready_weights([basemesh, *extra_meshes], armature))
        warnings.extend(validate_gltf_materials(all_meshes))

        verts, tris = mesh_counts(all_meshes)
        bone_names = (
            [bone.name for bone in armature.data.bones if bone.use_deform]
            if armature is not None
            else []
        )

        out_dir.mkdir(parents=True, exist_ok=True)
        glb_path = out_dir / "humanoid.glb"
        pack_unused_masks = bool(extra_meshes) and not bake_team_colors
        export_glb(glb_path, all_meshes, armature, pack_unused_masks=pack_unused_masks)
        if not glb_path.is_file() or glb_path.stat().st_size == 0:
            raise RuntimeError("humanoid.glb export failed or produced an empty file.")

        exported_files = ["humanoid.glb"]
        if export_fbx_flag:
            fbx_path = out_dir / "humanoid.fbx"
            export_fbx(fbx_path, all_meshes, armature)
            if not fbx_path.is_file() or fbx_path.stat().st_size == 0:
                raise RuntimeError("humanoid.fbx export failed or produced an empty file.")
            exported_files.append("humanoid.fbx")

        metrics = {
            "verts": verts,
            "tris": tris,
            "bones": len(bone_names),
            "height_m": round(final_height_m, 4),
            "rig_type": rig_type,
            "files": exported_files,
            "warnings": warnings,
            "outfit_preset": outfit_preset,
            "hair_preset": hair_preset,
            "wardrobe_pieces": wardrobe_pieces,
            "cloth_pin_meshes": cloth_pin_meshes,
            "attached_sockets": attached_sockets,
            "bake_team_colors": bake_team_colors,
            "bone_names": bone_names,
        }
        metrics_path.parent.mkdir(parents=True, exist_ok=True)
        metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")


def main() -> int:
    args = _parse_args(sys.argv)
    config_path = Path(args.config).resolve()
    out_dir = Path(args.out_dir).resolve()
    metrics_path = Path(args.metrics).resolve()
    if not config_path.is_file():
        print(f"Config file not found: {config_path}", file=sys.stderr)
        return 1
    config = json.loads(config_path.read_text(encoding="utf-8"))
    _run(config, out_dir, metrics_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
