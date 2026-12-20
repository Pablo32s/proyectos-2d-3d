"""Unit tests for Pro domain value objects and presets (GAME_READY_SPEC §2-§5)."""

from __future__ import annotations

import dataclasses
import unittest
from pathlib import Path

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.game_creature import (
    GAME_CREATURE_CHROMA_BOOST,
    AlbedoProjectionRequest,
    GameCreatureConfig,
    PbrBakeConfig,
    PbrBakeRequest,
    RoughnessStyle,
    TextureSource,
)
from pro_studio.domain.game_presets import (
    EntityPreset,
    EntityType,
    ExportSettings,
    TargetEngine,
    preset_for,
)
from studio.domain.value_objects import OctreeResolution


class TestEntityTypeAndPoses(unittest.TestCase):
    def test_parse_accepts_spec_aliases(self):
        self.assertIs(EntityType.parse("criatura"), EntityType.CREATURE)
        self.assertIs(EntityType.parse("creature"), EntityType.CREATURE)
        self.assertIs(EntityType.parse(" animal "), EntityType.ANIMAL)
        self.assertIs(EntityType.parse("objeto"), EntityType.PROP)
        self.assertIs(EntityType.parse("prop"), EntityType.PROP)

    def test_parse_rejects_unknown_entity(self):
        with self.assertRaises(ProValidationError):
            EntityType.parse("robot")

    def test_pose_clauses_match_spec_verbatim(self):
        self.assertEqual(
            EntityType.CREATURE.pose_clause,
            "neutral symmetrical standing pose with limbs, tail, and accessories "
            "clearly separated from the torso",
        )
        self.assertEqual(
            EntityType.ANIMAL.pose_clause,
            "neutral standing quadruped pose with all four legs clearly separated "
            "and visible from every angle",
        )
        self.assertEqual(
            EntityType.PROP.pose_clause,
            "centered symmetrical neutral orientation, floating cleanly with no "
            "ground contact shadows",
        )


class TestPresets(unittest.TestCase):
    def test_creature_and_animal_budgets(self):
        for entity in (EntityType.CREATURE, EntityType.ANIMAL):
            preset = preset_for(entity)
            self.assertEqual((preset.min_quads, preset.max_quads), (5000, 6000))
            self.assertEqual(preset.max_triangles, 12000)
            self.assertEqual(preset.entity_type, entity)

    def test_prop_budget(self):
        preset = preset_for(EntityType.PROP)
        self.assertEqual((preset.min_quads, preset.max_quads), (1500, 2000))
        self.assertEqual(preset.max_triangles, 4000)

    def test_invalid_preset_rejected(self):
        with self.assertRaises(ProValidationError):
            EntityPreset(EntityType.PROP, 2000, 1500, 1750, 4000)


class TestTargetEngine(unittest.TestCase):
    def test_parse_and_formats(self):
        self.assertIs(TargetEngine.parse("UNIVERSAL_GLB"), TargetEngine.UNIVERSAL_GLB)
        self.assertIs(TargetEngine.parse("godot"), TargetEngine.GODOT)
        for engine in TargetEngine:
            self.assertEqual(engine.primary_format, "glb")
        with self.assertRaises(ProValidationError):
            TargetEngine.parse("blender")

    def test_optional_fbx_only_unity_and_unreal(self):
        self.assertTrue(TargetEngine.UNITY.supports_optional_fbx)
        self.assertTrue(TargetEngine.UNREAL.supports_optional_fbx)
        self.assertFalse(TargetEngine.GODOT.supports_optional_fbx)
        self.assertFalse(TargetEngine.UNIVERSAL_GLB.supports_optional_fbx)
        ExportSettings(TargetEngine.UNITY, export_fbx=True)
        with self.assertRaises(ProValidationError):
            ExportSettings(TargetEngine.GODOT, export_fbx=True)
        with self.assertRaises(ProValidationError):
            ExportSettings(TargetEngine.UNIVERSAL_GLB, export_fbx=True)


class TestGameCreatureConfig(unittest.TestCase):
    def test_defaults_and_immutability(self):
        cfg = GameCreatureConfig(entity_type=EntityType.CREATURE)
        self.assertEqual(cfg.target_quads, 5500)
        self.assertEqual(cfg.height_m, 1.0)
        self.assertEqual(cfg.target_engine, TargetEngine.UNIVERSAL_GLB)
        self.assertEqual(cfg.texture_source, TextureSource.BLENDER_4VIEW)
        self.assertEqual(cfg.roughness_style, RoughnessStyle.STYLIZED)
        self.assertEqual(cfg.preset.max_triangles, 12000)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            cfg.height_m = 2.0  # type: ignore[misc]

    def test_quad_budget_enforced_per_entity(self):
        with self.assertRaises(ProValidationError):
            GameCreatureConfig(entity_type=EntityType.CREATURE, target_quads=4999)
        with self.assertRaises(ProValidationError):
            GameCreatureConfig(entity_type=EntityType.CREATURE, target_quads=6001)
        with self.assertRaises(ProValidationError):
            GameCreatureConfig(entity_type=EntityType.PROP, target_quads=1500 - 1)
        with self.assertRaises(ProValidationError):
            GameCreatureConfig(entity_type=EntityType.PROP, target_quads=2001)
        GameCreatureConfig(entity_type=EntityType.PROP, target_quads=2000)

    def test_invalid_height_steps_and_resolution(self):
        with self.assertRaises(ProValidationError):
            GameCreatureConfig(entity_type=EntityType.PROP, height_m=0.0)
        with self.assertRaises(ProValidationError):
            GameCreatureConfig(entity_type=EntityType.PROP, height_m=21.0)
        with self.assertRaises(ProValidationError):
            GameCreatureConfig(entity_type=EntityType.PROP, steps=0)
        with self.assertRaises(ProValidationError):
            GameCreatureConfig(entity_type=EntityType.PROP, guidance_scale=20.0)
        with self.assertRaises(ProValidationError):
            GameCreatureConfig(entity_type=EntityType.PROP, seed=-1)
        with self.assertRaises(ProValidationError):
            GameCreatureConfig(entity_type=EntityType.PROP, resolution=999)  # type: ignore[arg-type]
        cfg = GameCreatureConfig(entity_type=EntityType.PROP, resolution=OctreeResolution(256))
        self.assertEqual(int(cfg.resolution), 256)

    def test_roughness_values_and_texture_source(self):
        self.assertEqual(RoughnessStyle.STYLIZED.roughness, 0.55)
        self.assertEqual(RoughnessStyle.PLASTIC_LEATHER.roughness, 0.45)
        self.assertIs(RoughnessStyle.parse("plastic_leather"), RoughnessStyle.PLASTIC_LEATHER)
        self.assertIs(TextureSource.parse("hunyuan_paint"), TextureSource.HUNYUAN_PAINT)
        with self.assertRaises(ProValidationError):
            TextureSource.parse("rembg")


class TestPbrBakeVos(unittest.TestCase):
    def test_pbr_bake_config_defaults_match_spec(self):
        pbr = PbrBakeConfig()
        self.assertEqual(pbr.normal_map_size, 2048)
        self.assertEqual(pbr.ao_map_size, 2048)
        self.assertEqual(pbr.ao_samples, 16)
        self.assertEqual(pbr.cage_extrusion, 0.02)
        self.assertEqual(pbr.max_ray_distance, 0.05)
        self.assertEqual(GAME_CREATURE_CHROMA_BOOST, 1.15)
        with self.assertRaises(ProValidationError):
            PbrBakeConfig(cage_extrusion=0.0)

    def test_albedo_projection_request_validates(self):
        req = AlbedoProjectionRequest(
            low_poly_path=Path("/tmp/low.obj"),
            views_dir=Path("/tmp"),
            prefix="abc",
            out_projected_blend_path=Path("/tmp/p.blend"),
            out_albedo_png_path=Path("/tmp/a.png"),
        )
        self.assertEqual(req.chroma_boost, GAME_CREATURE_CHROMA_BOOST)
        self.assertEqual(req.bake_res, 2048)
        with self.assertRaises(ProValidationError):
            AlbedoProjectionRequest(
                low_poly_path=Path("/tmp/low.obj"),
                views_dir=Path("/tmp"),
                prefix="../evil",
                out_projected_blend_path=Path("/tmp/p.blend"),
                out_albedo_png_path=Path("/tmp/a.png"),
            )

    def test_pbr_bake_request_requires_low_poly_or_projected_blend(self):
        base = dict(
            high_poly_path=Path("/tmp/h.obj"),
            albedo_png_path=Path("/tmp/a.png"),
            out_glb_path=Path("/tmp/o.glb"),
            out_normal_png_path=Path("/tmp/n.png"),
            out_ao_png_path=Path("/tmp/ao.png"),
        )
        with self.assertRaises(ProValidationError):
            PbrBakeRequest(**base)
        req = PbrBakeRequest(**base, projected_blend_path=Path("/tmp/p.blend"))
        self.assertEqual(req.roughness, 0.55)
        self.assertEqual(req.height_m, 1.0)
        with self.assertRaises(ProValidationError):
            PbrBakeRequest(**base, projected_blend_path=Path("/tmp/p.blend"), roughness=1.5)


if __name__ == "__main__":
    unittest.main()
