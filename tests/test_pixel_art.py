"""Unit and API tests for the isolated Pro 2D Pixel Art module (Fase 1: Bloques A + C).

Runs fully on CPU without GPU, torch, Hunyuan3D, Blender, or trimesh.
"""

from __future__ import annotations

from collections import deque
import ast
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from pro_studio.api.app_factory import create_pro_app
from pro_studio.api.pixel_art_routes import create_pixel_art_router
from pro_studio.application.use_cases.process_pixel_art import ProcessPixelArtUseCase
from pro_studio.domain.errors import ProDomainError, ProValidationError
from pro_studio.domain.pixel_art import (
    AnimationName,
    AnimationSpec,
    AssetCategory,
    DitheringMode,
    PalettePreset,
    PixelArtConfig,
    SpriteResolution,
)
from pro_studio.domain.pixel_art_palettes import GAMEBOY_PALETTE, PALETTES
from pro_studio.infrastructure.pixel_art.bg_remover_adapter import (
    FreeForegroundRemoverAdapter,
    _fallback_remove_background,
)
from pro_studio.infrastructure.pixel_art.pixel_art_repository import (
    FilesystemPixelArtRepository,
)
from pro_studio.infrastructure.pixel_art.pixel_cleaner import (
    PixelCleaner,
    autocrop_sprite,
    binarize_alpha,
    normalize_canvas,
)
from pro_studio.infrastructure.pixel_art.procedural_animator import (
    ProceduralAnimator,
    _detect_biped_silhouette,
    _sprite_bounds,
)
from pro_studio.infrastructure.pixel_art.spritesheet_packer import SpriteSheetPacker

_FORBIDDEN_IMPORTS = {"hy3dgen", "hunyuan3d", "bpy", "trimesh", "torch", "blender"}
_REPO_ROOT = Path(__file__).resolve().parent.parent


class _UnconfiguredGemini:
    is_configured = False


class _FakeBackgroundRemover:
    """Deterministic CPU-only background remover fake for isolated tests."""

    def __init__(self) -> None:
        self.calls = 0

    def remove_background(self, image: Image.Image) -> Image.Image:
        self.calls += 1
        return _fallback_remove_background(image)


def _encode_png(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _make_character_image(size: int = 64) -> Image.Image:
    """Build a multi-color RGBA character silhouette on a transparent background."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    # Head
    for y in range(10, 22):
        for x in range(24, 40):
            img.putpixel((x, y), (240, 200, 160, 255))
    # Torso (gradient shades for palette quantization coverage)
    for y in range(22, 42):
        for x in range(20, 44):
            img.putpixel((x, y), (40 + (x - 20) * 6, 80 + (y - 22) * 5, 190, 255))
    # Left leg & right leg
    for y in range(42, 56):
        for x in range(22, 30):
            img.putpixel((x, y), (30, 60, 100, 255))
        for x in range(34, 42):
            img.putpixel((x, y), (50, 90, 130, 255))
    return img


def _make_gradient_sprite(size: int = 64) -> Image.Image:
    """Build an RGBA square containing far more than 64 unique RGB colors."""
    arr = np.zeros((size, size, 4), dtype=np.uint8)
    for y in range(8, size - 8):
        for x in range(8, size - 8):
            arr[y, x] = (
                (x * 4) % 256,
                (y * 4) % 256,
                ((x + y) * 3) % 256,
                255,
            )
    return Image.fromarray(arr, mode="RGBA")


def _unique_opaque_colors(image: Image.Image) -> set[tuple[int, int, int]]:
    arr = np.asarray(image.convert("RGBA"), dtype=np.uint8)
    opaque = arr[..., 3] == 255
    return {tuple(int(c) for c in color) for color in arr[opaque, :3]}


def _assert_strict_binary_alpha(testcase: unittest.TestCase, image: Image.Image) -> None:
    arr = np.asarray(image.convert("RGBA"), dtype=np.uint8)
    alphas = set(int(a) for a in np.unique(arr[..., 3]))
    testcase.assertTrue(alphas.issubset({0, 255}), f"Expected binary alpha {{0, 255}}, got {alphas}")
    transparent = arr[..., 3] == 0
    if np.any(transparent):
        testcase.assertTrue(
            np.all(arr[transparent, :3] == 0),
            "Transparent pixels must have zeroed RGB channels.",
        )


def _darkest_color(colors: tuple[tuple[int, int, int], ...]) -> tuple[int, int, int]:
    return min(colors, key=lambda c: c[0] * 299 + c[1] * 587 + c[2] * 114)


def _count_connected_components(image: Image.Image) -> int:
    """Count 4-connected opaque components in an RGBA image (pure Python/NumPy)."""
    arr = np.asarray(image.convert("RGBA"), dtype=np.uint8)
    opaque = arr[..., 3] > 0
    h, w = opaque.shape
    visited = np.zeros((h, w), dtype=bool)
    components = 0
    for y in range(h):
        for x in range(w):
            if not opaque[y, x] or visited[y, x]:
                continue
            components += 1
            queue = deque([(y, x)])
            visited[y, x] = True
            while queue:
                cy, cx = queue.popleft()
                for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                    if 0 <= ny < h and 0 <= nx < w and opaque[ny, nx] and not visited[ny, nx]:
                        visited[ny, nx] = True
                        queue.append((ny, nx))
    return components


def _make_compact_circle(size: int = 32, radius: int = 10) -> Image.Image:
    """Build a solid opaque circle (slime/orb-like compact silhouette)."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    cx = size // 2
    cy = size - radius - 2
    for y in range(size):
        for x in range(size):
            if (x - cx) ** 2 + (y - cy) ** 2 <= radius ** 2:
                img.putpixel((x, y), (70, 190, 120, 255))
    return img


def _make_compact_block(size: int = 32) -> Image.Image:
    """Build a solid opaque rectangular block (compact creature/crate silhouette)."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    for y in range(8, size - 2):
        for x in range(8, size - 8):
            img.putpixel((x, y), (180, 110, 60, 255))
    return img


def _make_biped_sprite(size: int = 32, gap_width: int = 4) -> Image.Image:
    """Build a synthetic biped with solid torso and two clearly separated legs."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    cx = size // 2
    # Head
    for y in range(4, 10):
        for x in range(cx - 4, cx + 4):
            img.putpixel((x, y), (240, 200, 160, 255))
    # Torso
    for y in range(10, 20):
        for x in range(cx - 6, cx + 6):
            img.putpixel((x, y), (60, 120, 200, 255))
    # Legs separated by a clear central gap down to the bottom
    left_gap_end = cx - gap_width // 2
    right_gap_start = left_gap_end + gap_width
    for y in range(20, size - 2):
        for x in range(cx - 6, left_gap_end):
            img.putpixel((x, y), (30, 60, 120, 255))
        for x in range(right_gap_start, cx + 6):
            img.putpixel((x, y), (45, 80, 145, 255))
    return img


def _build_isolated_pixel_art_app(output_dir: Path) -> tuple[FastAPI, _FakeBackgroundRemover]:
    remover = _FakeBackgroundRemover()
    use_case = ProcessPixelArtUseCase(
        background_remover=remover,
        cleaner=PixelCleaner(),
        animator=ProceduralAnimator(),
        packer=SpriteSheetPacker(),
        repository=FilesystemPixelArtRepository(output_dir),
    )
    app = FastAPI()
    app.include_router(create_pixel_art_router(pixel_art_uc=use_case))
    return app, remover


class TestPixelArtIsolation(unittest.TestCase):
    """Enforces zero imports of 3D or GPU stacks inside the Pixel Art module."""

    def test_no_3d_or_torch_imports_in_pixel_art_module(self) -> None:
        pixel_art_files = [
            _REPO_ROOT / "pro_studio" / "domain" / "pixel_art.py",
            _REPO_ROOT / "pro_studio" / "domain" / "pixel_art_palettes.py",
            _REPO_ROOT / "pro_studio" / "domain" / "pixel_art_ports.py",
            _REPO_ROOT / "pro_studio" / "application" / "pixel_art_dtos.py",
            _REPO_ROOT / "pro_studio" / "application" / "use_cases" / "process_pixel_art.py",
            _REPO_ROOT / "pro_studio" / "api" / "pixel_art_routes.py",
            _REPO_ROOT / "pro_studio" / "api" / "pixel_art_schemas.py",
            *sorted((_REPO_ROOT / "pro_studio" / "infrastructure" / "pixel_art").glob("*.py")),
        ]
        for file_path in pixel_art_files:
            tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        root = alias.name.split(".", 1)[0].lower()
                        self.assertNotIn(root, _FORBIDDEN_IMPORTS, f"Forbidden import {alias.name} in {file_path}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    root = node.module.split(".", 1)[0].lower()
                    self.assertNotIn(root, _FORBIDDEN_IMPORTS, f"Forbidden import {node.module} in {file_path}")


class TestPixelArtDomainAndClean(unittest.TestCase):
    """Tests domain value objects, binary alpha, grid snapping, quantization, and 1px outline."""

    def test_sprite_resolution_parsing(self) -> None:
        self.assertEqual(SpriteResolution.parse(16), SpriteResolution.R16)
        self.assertEqual(SpriteResolution.parse("32"), SpriteResolution.R32)
        self.assertEqual(SpriteResolution.parse("64"), SpriteResolution.R64)
        self.assertEqual(SpriteResolution.parse(SpriteResolution.R128), SpriteResolution.R128)
        for bad in (33, True, "not-a-number"):
            with self.assertRaises(ProValidationError):
                SpriteResolution.parse(bad)

    def test_asset_category_and_pivots(self) -> None:
        for raw in ("character_side", "character_topdown"):
            category = AssetCategory.parse(raw)
            self.assertTrue(category.is_character)
            self.assertEqual(category.pivot, {"x": 0.5, "y": 1.0})
            self.assertEqual(category.placement, "bottom-center")

        item = AssetCategory.parse("item_prop")
        self.assertFalse(item.is_character)
        self.assertEqual(item.pivot, {"x": 0.5, "y": 0.5})
        self.assertEqual(item.placement, "center")

        with self.assertRaises(ProValidationError):
            AssetCategory.parse("invalid-cat")

    def test_dithering_and_palette_parsing(self) -> None:
        self.assertEqual(DitheringMode.parse("none"), DitheringMode.NONE)
        self.assertEqual(DitheringMode.parse("floyd-steinberg"), DitheringMode.FLOYD_STEINBERG)
        self.assertEqual(DitheringMode.parse("BAYER"), DitheringMode.BAYER)
        self.assertEqual(PalettePreset.parse("pico-8"), PalettePreset.PICO8)
        self.assertEqual(PalettePreset.parse("GAMEBOY"), PalettePreset.GAMEBOY)
        self.assertEqual(PalettePreset.parse("endesga32"), PalettePreset.ENDESGA32)
        self.assertEqual(PalettePreset.parse("snes"), PalettePreset.SNES)
        self.assertEqual(PalettePreset.parse("adaptive"), PalettePreset.ADAPTIVE)
        with self.assertRaises(ProValidationError):
            PalettePreset.parse("unknown-palette")
        with self.assertRaises(ProValidationError):
            DitheringMode.parse("atkinson")

    def test_pixel_art_config_and_animation_spec_validation(self) -> None:
        cfg = PixelArtConfig(resolution=32, palette="pico8", colors=16, outline_enabled=True)
        self.assertEqual(cfg.size, 32)
        self.assertEqual(cfg.palette_colors, 16)
        self.assertTrue(cfg.outline_enabled)
        self.assertEqual(cfg.generate_animations, (AnimationName.IDLE, AnimationName.WALK, AnimationName.RUN))

        with self.assertRaises(ProValidationError):
            PixelArtConfig(colors=15)
        with self.assertRaises(ProValidationError):
            PixelArtConfig(colors=True)
        with self.assertRaises(ProValidationError):
            PixelArtConfig(alpha_threshold=0)
        with self.assertRaises(ProValidationError):
            PixelArtConfig(alpha_threshold=300)
        with self.assertRaises(ProValidationError):
            PixelArtConfig(generate_animations="")
        with self.assertRaises(ProValidationError):
            AnimationSpec(AnimationName.IDLE, frames=0, fps=4)
        with self.assertRaises(ProValidationError):
            AnimationSpec(AnimationName.IDLE, frames=4, fps=120)

    def test_strict_binary_alpha_and_threshold_boundary(self) -> None:
        img = Image.new("RGBA", (12, 12), (0, 0, 0, 0))
        img.putpixel((2, 2), (255, 0, 0, 127))  # Below threshold -> cleared
        img.putpixel((5, 5), (0, 255, 0, 128))  # Equal to threshold -> opaque 255
        img.putpixel((8, 8), (0, 0, 255, 200))  # Above threshold -> opaque 255

        binarized = binarize_alpha(img, threshold=128)
        _assert_strict_binary_alpha(self, binarized)
        self.assertEqual(binarized.getpixel((2, 2)), (0, 0, 0, 0))
        self.assertEqual(binarized.getpixel((5, 5)), (0, 255, 0, 255))
        self.assertEqual(binarized.getpixel((8, 8)), (0, 0, 255, 255))

        with self.assertRaises(ProValidationError):
            binarize_alpha(Image.new("RGBA", (8, 8), (10, 20, 30, 50)), threshold=128)

    def test_autocrop_and_normalize_canvas_pivot_placement(self) -> None:
        img = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
        for y in range(40, 60):
            for x in range(40, 60):
                img.putpixel((x, y), (100, 150, 200, 255))

        cropped = autocrop_sprite(img)
        self.assertEqual(cropped.size, (20, 20))

        char_canvas = normalize_canvas(
            cropped,
            SpriteResolution.R32,
            AssetCategory.CHARACTER_SIDE,
            outline_enabled=False,
        )
        self.assertEqual(char_canvas.size, (32, 32))
        self.assertEqual(char_canvas.mode, "RGBA")
        _assert_strict_binary_alpha(self, char_canvas)
        ys_char = np.where(np.asarray(char_canvas)[..., 3] == 255)[0]
        self.assertEqual(int(ys_char.max()), 31)  # Bottom-center pivot touches canvas floor

        item_canvas = normalize_canvas(
            cropped,
            SpriteResolution.R32,
            AssetCategory.ITEM_PROP,
            outline_enabled=False,
        )
        ys_item = np.where(np.asarray(item_canvas)[..., 3] == 255)[0]
        self.assertEqual(int(ys_item.min()), 1)
        self.assertEqual(int(ys_item.max()), 30)  # Centered vertically with 1px margin

        with self.assertRaises(ProValidationError):
            autocrop_sprite(Image.new("RGBA", (10, 10), (0, 0, 0, 0)))

    def test_pixel_cleaner_exact_grid_and_binary_alpha_all_resolutions(self) -> None:
        source = _make_character_image(64)
        cleaner = PixelCleaner()
        for resolution in SpriteResolution:
            for category in (AssetCategory.CHARACTER_SIDE, AssetCategory.ITEM_PROP):
                config = PixelArtConfig(
                    resolution=resolution,
                    category=category,
                    palette=PalettePreset.ADAPTIVE,
                    colors=16,
                    outline_enabled=True,
                )
                cleaned = cleaner.clean(source, config)
                self.assertEqual(cleaned.size, (resolution.value, resolution.value))
                self.assertEqual(cleaned.mode, "RGBA")
                _assert_strict_binary_alpha(self, cleaned)

    def test_pixel_cleaner_adaptive_palette_quantization(self) -> None:
        source = _make_gradient_sprite(64)
        self.assertGreater(len(_unique_opaque_colors(source)), 64)
        cleaner = PixelCleaner()

        for limit in (8, 16):
            for mode in DitheringMode:
                config = PixelArtConfig(
                    resolution=SpriteResolution.R32,
                    category=AssetCategory.ITEM_PROP,
                    palette=PalettePreset.ADAPTIVE,
                    colors=limit,
                    dithering=mode,
                    outline_enabled=False,
                )
                cleaned = cleaner.clean(source, config)
                _assert_strict_binary_alpha(self, cleaned)
                colors = _unique_opaque_colors(cleaned)
                self.assertGreater(len(colors), 0)
                self.assertLessEqual(
                    len(colors),
                    limit,
                    f"Adaptive quantization ({mode.value}) exceeded {limit} colors: {len(colors)}",
                )

    def test_pixel_cleaner_preset_palette_quantization(self) -> None:
        source = _make_gradient_sprite(64)
        cleaner = PixelCleaner()

        for preset_name, palette_obj in PALETTES.items():
            allowed = set(palette_obj.colors)
            for mode in DitheringMode:
                config = PixelArtConfig(
                    resolution=SpriteResolution.R32,
                    category=AssetCategory.ITEM_PROP,
                    palette=PalettePreset.parse(preset_name),
                    dithering=mode,
                    outline_enabled=False,
                )
                cleaned = cleaner.clean(source, config)
                _assert_strict_binary_alpha(self, cleaned)
                used = _unique_opaque_colors(cleaned)
                self.assertGreater(len(used), 0)
                self.assertTrue(
                    used.issubset(allowed),
                    f"Preset '{preset_name}' with dithering '{mode.value}' leaked off-palette colors.",
                )

    def test_pixel_cleaner_1px_outline_black_and_darkest(self) -> None:
        # Solid square ensures an unambiguous rectangular silhouette before outlining.
        source = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
        for y in range(4, 16):
            for x in range(4, 16):
                source.putpixel((x, y), (140, 175, 20, 255))

        cleaner = PixelCleaner()
        base_cfg = PixelArtConfig(
            resolution=SpriteResolution.R32,
            category=AssetCategory.CHARACTER_SIDE,
            palette=PalettePreset.GAMEBOY,
            outline_enabled=False,
        )
        black_outline_cfg = PixelArtConfig(
            resolution=SpriteResolution.R32,
            category=AssetCategory.CHARACTER_SIDE,
            palette=PalettePreset.GAMEBOY,
            outline_enabled=True,
            outline_darkest=False,
        )
        darkest_outline_cfg = PixelArtConfig(
            resolution=SpriteResolution.R32,
            category=AssetCategory.CHARACTER_SIDE,
            palette=PalettePreset.GAMEBOY,
            outline_enabled=True,
            outline_darkest=True,
        )

        # Compare against a no-outline run normalized with the same outline margins.
        ref_canvas = normalize_canvas(
            autocrop_sprite(source),
            SpriteResolution.R32,
            AssetCategory.CHARACTER_SIDE,
            outline_enabled=True,
        )
        ref_opaque = np.asarray(ref_canvas, dtype=np.uint8)[..., 3] == 255
        expected_ring = np.zeros_like(ref_opaque)
        expected_ring[1:, :] |= ref_opaque[:-1, :]
        expected_ring[:-1, :] |= ref_opaque[1:, :]
        expected_ring[:, 1:] |= ref_opaque[:, :-1]
        expected_ring[:, :-1] |= ref_opaque[:, 1:]
        expected_ring &= ~ref_opaque

        cleaned_no_outline = cleaner.clean(source, base_cfg)
        cleaned_black = cleaner.clean(source, black_outline_cfg)
        cleaned_darkest = cleaner.clean(source, darkest_outline_cfg)

        for img in (cleaned_no_outline, cleaned_black, cleaned_darkest):
            self.assertEqual(img.size, (32, 32))
            _assert_strict_binary_alpha(self, img)

        black_arr = np.asarray(cleaned_black, dtype=np.uint8)
        darkest_arr = np.asarray(cleaned_darkest, dtype=np.uint8)

        # Strictly 1px 4-connected ring added around the silhouette; nothing outside.
        added_black = (black_arr[..., 3] == 255) & ~ref_opaque
        added_darkest = (darkest_arr[..., 3] == 255) & ~ref_opaque
        self.assertTrue(np.any(expected_ring))
        self.assertTrue(np.array_equal(added_black, expected_ring))
        self.assertTrue(np.array_equal(added_darkest, expected_ring))

        ring_colors_black = {tuple(int(c) for c in px) for px in black_arr[expected_ring, :3]}
        ring_colors_darkest = {tuple(int(c) for c in px) for px in darkest_arr[expected_ring, :3]}
        self.assertEqual(ring_colors_black, {(0, 0, 0)})
        self.assertEqual(ring_colors_darkest, {_darkest_color(GAMEBOY_PALETTE.colors)})


class TestPixelArtAnimatorAndPacker(unittest.TestCase):
    """Tests procedural frame generation (idle, walk, run) and spritesheet.json export."""

    def _clean_character_32(self) -> Image.Image:
        cleaner = PixelCleaner()
        config = PixelArtConfig(
            resolution=SpriteResolution.R32,
            category=AssetCategory.CHARACTER_SIDE,
            palette=PalettePreset.GAMEBOY,
            outline_enabled=False,
        )
        return cleaner.clean(_make_character_image(64), config)

    def test_procedural_animator_idle_walk_run_behavior(self) -> None:
        base = self._clean_character_32()
        base_colors = _unique_opaque_colors(base)
        animator = ProceduralAnimator()
        config = PixelArtConfig(
            resolution=SpriteResolution.R32,
            category=AssetCategory.CHARACTER_SIDE,
            generate_animations=(AnimationName.IDLE, AnimationName.WALK, AnimationName.RUN),
        )
        frames_dict = animator.generate(base, config)

        self.assertEqual(set(frames_dict.keys()), {"idle", "walk", "run"})
        sequences: dict[str, list[bytes]] = {}
        for name in ("idle", "walk", "run"):
            frames = frames_dict[name]
            self.assertEqual(len(frames), 4)
            raw_frames: list[bytes] = []
            for frame in frames:
                self.assertIsInstance(frame, Image.Image)
                self.assertEqual(frame.size, (32, 32))
                self.assertEqual(frame.mode, "RGBA")
                _assert_strict_binary_alpha(self, frame)
                self.assertTrue(_unique_opaque_colors(frame).issubset(base_colors))
                raw_frames.append(frame.tobytes())
            self.assertGreater(len(set(raw_frames)), 1, f"Animation '{name}' produced identical frames.")
            sequences[name] = raw_frames

        self.assertNotEqual(sequences["idle"], sequences["walk"])
        self.assertNotEqual(sequences["walk"], sequences["run"])
        self.assertNotEqual(sequences["idle"], sequences["run"])

    def test_procedural_animator_subset_and_errors(self) -> None:
        base = self._clean_character_32()
        animator = ProceduralAnimator()
        subset_cfg = PixelArtConfig(
            resolution=SpriteResolution.R32,
            generate_animations=(AnimationName.WALK,),
        )
        frames = animator.generate(base, subset_cfg)
        self.assertEqual(list(frames.keys()), ["walk"])
        self.assertEqual(len(frames["walk"]), 4)

        with self.assertRaises(ProValidationError):
            animator.generate(Image.new("RGBA", (32, 32), (0, 0, 0, 0)), subset_cfg)
        with self.assertRaises(ProValidationError):
            animator.generate(Image.new("RGBA", (16, 16), (255, 0, 0, 255)), subset_cfg)

    def test_spritesheet_packer_full_manifest_and_dimensions(self) -> None:
        base = self._clean_character_32()
        animator = ProceduralAnimator()
        packer = SpriteSheetPacker()

        char_cfg = PixelArtConfig(
            resolution=SpriteResolution.R32,
            category=AssetCategory.CHARACTER_SIDE,
            palette=PalettePreset.GAMEBOY,
            generate_animations=(AnimationName.IDLE, AnimationName.WALK, AnimationName.RUN),
        )
        frames = animator.generate(base, char_cfg)
        packed = packer.pack(base_sprite=base, frames=frames, config=char_cfg)

        self.assertEqual(packed.base_image.size, (32, 32))
        self.assertEqual(packed.spritesheet_image.size, (32 * 4, 32 * 3))
        self.assertEqual(packed.spritesheet_image.mode, "RGBA")
        _assert_strict_binary_alpha(self, packed.spritesheet_image)

        # Every packed cell must match its source frame pixel-for-pixel.
        for row, name in enumerate(("idle", "walk", "run")):
            for col, frame in enumerate(frames[name]):
                cell = packed.spritesheet_image.crop((col * 32, row * 32, (col + 1) * 32, (row + 1) * 32))
                self.assertEqual(cell.tobytes(), frame.tobytes())

        manifest = json.loads(json.dumps(packed.manifest))
        self.assertEqual(set(manifest.keys()), {"meta", "animations"})
        self.assertEqual(
            manifest["meta"],
            {
                "image": "spritesheet.png",
                "frame_width": 32,
                "frame_height": 32,
                "pivot": {"x": 0.5, "y": 1.0},
                "palette_colors": 4,
            },
        )
        self.assertEqual(
            manifest["animations"],
            {
                "idle": {"row": 0, "frames": 4, "fps": 4, "loop": True},
                "walk": {"row": 1, "frames": 4, "fps": 8, "loop": True},
                "run": {"row": 2, "frames": 4, "fps": 12, "loop": True},
            },
        )

        # Verify item_prop pivot switches to center (0.5, 0.5).
        item_cfg = PixelArtConfig(
            resolution=SpriteResolution.R32,
            category=AssetCategory.ITEM_PROP,
            generate_animations=(AnimationName.IDLE,),
        )
        item_frames = animator.generate(base, item_cfg)
        item_packed = packer.pack(base_sprite=base, frames=item_frames, config=item_cfg)
        self.assertEqual(item_packed.manifest["meta"]["pivot"], {"x": 0.5, "y": 0.5})

    def test_spritesheet_packer_rejects_missing_or_wrong_size_frames(self) -> None:
        base = self._clean_character_32()
        packer = SpriteSheetPacker()
        cfg = PixelArtConfig(resolution=SpriteResolution.R32, generate_animations=(AnimationName.IDLE,))
        with self.assertRaises(ProValidationError):
            packer.pack(base_sprite=base, frames={}, config=cfg)
        wrong_frames = {"idle": [Image.new("RGBA", (16, 16), (255, 0, 0, 255))] * 4}
        with self.assertRaises(ProValidationError):
            packer.pack(base_sprite=base, frames=wrong_frames, config=cfg)

    def test_compact_silhouettes_walk_run_no_center_crack_or_split(self) -> None:
        animator = ProceduralAnimator()
        config = PixelArtConfig(
            resolution=SpriteResolution.R32,
            category=AssetCategory.CHARACTER_SIDE,
            generate_animations=(AnimationName.WALK, AnimationName.RUN),
        )
        for label, base in (
            ("circle", _make_compact_circle(32, radius=10)),
            ("block", _make_compact_block(32)),
        ):
            with self.subTest(silhouette=label):
                base_arr = np.asarray(base, dtype=np.uint8)
                top, bottom, left, right = _sprite_bounds(base_arr)
                is_biped, _, _ = _detect_biped_silhouette(base_arr, top, bottom, left, right)
                self.assertFalse(is_biped, f"Compact {label} must not be classified as biped.")

                base_components = _count_connected_components(base)
                base_colors = _unique_opaque_colors(base)
                center_x = (left + right) // 2
                # Verify the base sprite itself is opaque at the central column.
                self.assertTrue(np.any(base_arr[top : bottom + 1, center_x, 3] > 0))

                frames_map = animator.generate(base, config)
                for anim_name in ("walk", "run"):
                    frames = frames_map[anim_name]
                    self.assertEqual(len(frames), 4)
                    raw_frames: list[bytes] = []
                    for idx, frame in enumerate(frames):
                        self.assertEqual(frame.size, (32, 32))
                        self.assertEqual(frame.mode, "RGBA")
                        _assert_strict_binary_alpha(self, frame)
                        self.assertTrue(_unique_opaque_colors(frame).issubset(base_colors))

                        f_arr = np.asarray(frame, dtype=np.uint8)
                        # No vertical transparent column/crack in the central axis where base was opaque.
                        center_col_alpha = f_arr[:, center_x, 3] > 0
                        self.assertTrue(
                            np.any(center_col_alpha),
                            f"{label} {anim_name}[{idx}] opened a fully transparent central column.",
                        )
                        opaque_ys = np.where(center_col_alpha)[0]
                        self.assertEqual(
                            int(opaque_ys.max() - opaque_ys.min() + 1),
                            int(opaque_ys.size),
                            f"{label} {anim_name}[{idx}] opened an internal gap along center_x={center_x}.",
                        )
                        # Check the central band never splits a row into disconnected left/right halves.
                        for y in range(f_arr.shape[0]):
                            row_alpha = f_arr[y, :, 3] > 0
                            if row_alpha[center_x]:
                                continue
                            has_left = bool(np.any(row_alpha[:center_x]))
                            has_right = bool(np.any(row_alpha[center_x + 1 :]))
                            self.assertFalse(
                                has_left and has_right,
                                f"{label} {anim_name}[{idx}] row y={y} split across central axis x={center_x}.",
                            )

                        self.assertLessEqual(
                            _count_connected_components(frame),
                            base_components,
                            f"{label} {anim_name}[{idx}] increased connected components.",
                        )
                        raw_frames.append(frame.tobytes())
                    self.assertGreater(
                        len(set(raw_frames)),
                        1,
                        f"{label} {anim_name} produced identical frames.",
                    )

    def test_biped_silhouette_walk_run_keeps_torso_connected(self) -> None:
        animator = ProceduralAnimator()
        config = PixelArtConfig(
            resolution=SpriteResolution.R32,
            category=AssetCategory.CHARACTER_SIDE,
            generate_animations=(AnimationName.WALK, AnimationName.RUN),
        )
        for gap_width in (2, 4):
            with self.subTest(gap_width=gap_width):
                base = _make_biped_sprite(32, gap_width=gap_width)
                base_arr = np.asarray(base, dtype=np.uint8)
                top, bottom, left, right = _sprite_bounds(base_arr)
                is_biped, split_x, legs_start_y = _detect_biped_silhouette(base_arr, top, bottom, left, right)
                self.assertTrue(is_biped, f"Biped (gap={gap_width}) should be detected as biped.")
                self.assertTrue(
                    np.all(base_arr[legs_start_y : bottom + 1, split_x, 3] == 0),
                    "Detected split_x must lie inside the transparent leg gap.",
                )

                base_components = _count_connected_components(base)
                self.assertEqual(base_components, 1)
                frames_map = animator.generate(base, config)
                for anim_name in ("walk", "run"):
                    frames = frames_map[anim_name]
                    raw_frames: list[bytes] = []
                    for idx, frame in enumerate(frames):
                        self.assertEqual(frame.size, (32, 32))
                        _assert_strict_binary_alpha(self, frame)
                        self.assertLessEqual(
                            _count_connected_components(frame),
                            base_components,
                            f"Biped (gap={gap_width}) {anim_name}[{idx}] disconnected torso/legs.",
                        )
                        raw_frames.append(frame.tobytes())
                    self.assertGreater(len(set(raw_frames)), 1)

    def test_static_only_domain_animator_and_packer(self) -> None:
        cfg = PixelArtConfig(
            resolution=SpriteResolution.R32,
            category=AssetCategory.ITEM_PROP,
            palette=PalettePreset.GAMEBOY,
            static_only=True,
        )
        self.assertTrue(cfg.static_only)
        self.assertEqual(cfg.generate_animations, ())
        self.assertEqual(cfg.animation_specs, ())

        base = _make_compact_circle(32, radius=8)
        animator = ProceduralAnimator()
        frames = animator.generate(base, cfg)
        self.assertEqual(frames, {})

        packer = SpriteSheetPacker()
        packed = packer.pack(base_sprite=base, frames=frames, config=cfg)
        self.assertEqual(packed.base_image.size, (32, 32))
        self.assertEqual(packed.spritesheet_image.size, (32, 32))
        self.assertEqual(packed.spritesheet_image.tobytes(), base.tobytes())
        self.assertEqual(packed.manifest["animations"], {})
        self.assertEqual(
            packed.manifest["meta"],
            {
                "image": "spritesheet.png",
                "frame_width": 32,
                "frame_height": 32,
                "pivot": {"x": 0.5, "y": 0.5},
                "palette_colors": 4,
            },
        )


class TestPixelArtBackgroundRemover(unittest.TestCase):
    """Tests CPU background removal adapter and Pillow/NumPy fallback."""

    def test_fallback_background_removal_strips_background(self) -> None:
        img = Image.new("RGBA", (40, 40), (255, 255, 255, 255))
        for y in range(10, 30):
            for x in range(10, 30):
                img.putpixel((x, y), (200, 50, 50, 255))

        removed = _fallback_remove_background(img)
        self.assertEqual(removed.size, (40, 40))
        self.assertEqual(removed.mode, "RGBA")
        _assert_strict_binary_alpha(self, removed)
        self.assertEqual(removed.getpixel((0, 0)), (0, 0, 0, 0))
        self.assertEqual(removed.getpixel((20, 20)), (200, 50, 50, 255))

    def test_adapter_with_custom_segmenter_and_fallback(self) -> None:
        img = Image.new("RGBA", (20, 20), (255, 255, 255, 255))
        for y in range(6, 14):
            for x in range(6, 14):
                img.putpixel((x, y), (100, 20, 20, 255))

        with patch(
            "pro_studio.infrastructure.pixel_art.bg_remover_adapter._load_rembg",
            side_effect=ImportError("mocked offline"),
        ), patch(
            "pro_studio.infrastructure.pixel_art.bg_remover_adapter._load_free_vision",
            side_effect=ImportError("no free vision"),
        ):
            adapter_custom = FreeForegroundRemoverAdapter(segmenter=lambda im: im.convert("RGBA"))
            result_custom = adapter_custom.remove_background(img)
            self.assertEqual(result_custom.size, (20, 20))

            adapter_fallback = FreeForegroundRemoverAdapter()
            result_fallback = adapter_fallback.remove_background(img)
            self.assertEqual(result_fallback.getpixel((0, 0))[3], 0)
            self.assertEqual(result_fallback.getpixel((10, 10)), (100, 20, 20, 255))


class TestPixelArtApiAndRepository(unittest.TestCase):
    """Tests FastAPI Pixel Art routes (valid and invalid payloads) and UUID persistence."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.pro_output = self.root / "pro"
        self.free_output = self.root / "free"
        self.isolated_app, self.fake_remover = _build_isolated_pixel_art_app(self.pro_output)
        self.client = TestClient(self.isolated_app)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_options_endpoint(self) -> None:
        response = self.client.get("/api/pro/pixel-art/options")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["resolutions"], [16, 32, 64, 128])
        self.assertEqual(body["categories"], ["character_side", "character_topdown", "item_prop"])
        self.assertIn("adaptive", body["palettes"])
        self.assertIn("pico8", body["palettes"])
        self.assertIn("gameboy", body["palettes"])
        self.assertEqual(body["palette_colors"], [8, 16, 32, 64])
        self.assertEqual(body["dithering_modes"], ["none", "floyd-steinberg", "bayer"])
        self.assertEqual(body["animations"], ["idle", "walk", "run"])

    def test_process_endpoint_valid_full_pipeline_and_json_export(self) -> None:
        source = Image.new("RGBA", (64, 64), (255, 255, 255, 255))
        character = _make_character_image(64)
        source.alpha_composite(character)

        response = self.client.post(
            "/api/pro/pixel-art/process",
            files={"file": ("hero.png", _encode_png(source), "image/png")},
            data={
                "resolution": "32",
                "category": "character_side",
                "palette": "gameboy",
                "colors": "16",
                "dithering": "none",
                "outline": "true",
                "outline_darkest": "true",
                "alpha_threshold": "128",
                "animations": "idle,walk,run",
                "remove_bg": "true",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.fake_remover.calls, 1)

        body = response.json()
        asset_id = body["id"]
        self.assertEqual(body["resolution"], 32)
        self.assertEqual(body["category"], "character_side")
        self.assertEqual(body["palette"], "gameboy")
        self.assertEqual(body["palette_colors"], 4)
        self.assertEqual(body["dithering"], "none")
        self.assertTrue(body["outline_enabled"])
        self.assertEqual(body["alpha_threshold"], 128)
        self.assertEqual(body["pivot"], {"x": 0.5, "y": 1.0})
        self.assertEqual(body["sprite_base_url"], f"/pro-outputs/pixel-art/{asset_id}/sprite_base.png")
        self.assertEqual(body["spritesheet_url"], f"/pro-outputs/pixel-art/{asset_id}/spritesheet.png")
        self.assertEqual(body["manifest_url"], f"/pro-outputs/pixel-art/{asset_id}/spritesheet.json")
        self.assertEqual(set(body["animations"].keys()), {"idle", "walk", "run"})

        repo = FilesystemPixelArtRepository(self.pro_output)
        asset_dir = repo.prepare_asset_dir(asset_id)
        base_path = asset_dir / "sprite_base.png"
        sheet_path = asset_dir / "spritesheet.png"
        manifest_path = asset_dir / "spritesheet.json"
        self.assertTrue(base_path.is_file())
        self.assertTrue(sheet_path.is_file())
        self.assertTrue(manifest_path.is_file())

        saved_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(saved_manifest, body["manifest"])
        self.assertEqual(saved_manifest["meta"]["frame_width"], 32)
        self.assertEqual(saved_manifest["meta"]["frame_height"], 32)
        self.assertEqual(saved_manifest["meta"]["image"], "spritesheet.png")

        with Image.open(base_path) as saved_base:
            self.assertEqual(saved_base.size, (32, 32))
            _assert_strict_binary_alpha(self, saved_base)
            self.assertTrue(_unique_opaque_colors(saved_base).issubset(set(GAMEBOY_PALETTE.colors)))

        with Image.open(sheet_path) as saved_sheet:
            self.assertEqual(saved_sheet.size, (128, 96))
            _assert_strict_binary_alpha(self, saved_sheet)

    def test_process_endpoint_remove_bg_false_skips_remover(self) -> None:
        png_bytes = _encode_png(_make_character_image(64))
        response = self.client.post(
            "/api/pro/pixel-art/process",
            files={"file": ("hero.png", png_bytes, "image/png")},
            data={"resolution": "32", "animations": "idle", "remove_bg": "false"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.fake_remover.calls, 0)
        self.assertEqual(list(response.json()["animations"].keys()), ["idle"])

    def test_process_endpoint_static_only_item_prop(self) -> None:
        png_bytes = _encode_png(_make_compact_circle(64, radius=16))
        response = self.client.post(
            "/api/pro/pixel-art/process",
            files={"file": ("potion.png", png_bytes, "image/png")},
            data={
                "resolution": "32",
                "category": "item_prop",
                "palette": "pico8",
                "static_only": "true",
                "animations": " , ",
                "remove_bg": "false",
            },
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["category"], "item_prop")
        self.assertEqual(body["pivot"], {"x": 0.5, "y": 0.5})
        self.assertEqual(body["animations"], {})
        self.assertEqual(body["manifest"]["animations"], {})
        repo = FilesystemPixelArtRepository(self.pro_output)
        sheet_path = repo.prepare_asset_dir(body["id"]) / "spritesheet.png"
        base_path = repo.prepare_asset_dir(body["id"]) / "sprite_base.png"
        with Image.open(sheet_path) as sheet_img, Image.open(base_path) as base_img:
            self.assertEqual(sheet_img.size, (32, 32))
            self.assertEqual(sheet_img.tobytes(), base_img.tobytes())

    def test_process_endpoint_validation_errors(self) -> None:
        valid_png = _encode_png(_make_character_image(64))
        invalid_cases = [
            ("bad_resolution", ("hero.png", valid_png, "image/png"), {"resolution": "999"}),
            ("bad_category", ("hero.png", valid_png, "image/png"), {"category": "vehicle"}),
            ("bad_palette", ("hero.png", valid_png, "image/png"), {"palette": "cga"}),
            ("bad_colors", ("hero.png", valid_png, "image/png"), {"colors": "12"}),
            ("bad_dithering", ("hero.png", valid_png, "image/png"), {"dithering": "ordered"}),
            ("bad_alpha_threshold", ("hero.png", valid_png, "image/png"), {"alpha_threshold": "0"}),
            ("blank_animations", ("hero.png", valid_png, "image/png"), {"animations": " , "}),
            ("unknown_animation", ("hero.png", valid_png, "image/png"), {"animations": "jump"}),
            ("empty_file", ("empty.png", b"", "image/png"), {"resolution": "32"}),
            ("corrupt_image", ("bad.png", b"not-a-valid-png", "image/png"), {"resolution": "32"}),
            (
                "all_transparent",
                ("blank.png", _encode_png(Image.new("RGBA", (16, 16), (0, 0, 0, 0))), "image/png"),
                {"resolution": "16", "remove_bg": "false"},
            ),
        ]
        for label, file_tuple, data in invalid_cases:
            with self.subTest(case=label):
                response = self.client.post(
                    "/api/pro/pixel-art/process",
                    files={"file": file_tuple},
                    data=data,
                )
                self.assertEqual(response.status_code, 400, f"Expected 400 for {label}, got {response.status_code}: {response.text}")

        # Missing required file upload fails FastAPI request validation with 422.
        missing_file = self.client.post("/api/pro/pixel-art/process", data={"resolution": "32"})
        self.assertEqual(missing_file.status_code, 422)

    def test_process_endpoint_error_mapping(self) -> None:
        valid_png = _encode_png(_make_character_image(64))

        class _DomainFailUseCase:
            def execute(self, cmd):
                raise ProDomainError("persistence unavailable")

        class _UnexpectedFailUseCase:
            def execute(self, cmd):
                raise RuntimeError("sensitive internal detail")

        import logging

        silent_logger = logging.getLogger("pro_studio.pixel_art.test_silent")
        silent_logger.addHandler(logging.NullHandler())
        silent_logger.propagate = False

        app_domain = FastAPI()
        app_domain.include_router(
            create_pixel_art_router(pixel_art_uc=_DomainFailUseCase(), logger=silent_logger)
        )
        resp_domain = TestClient(app_domain).post(
            "/api/pro/pixel-art/process",
            files={"file": ("hero.png", valid_png, "image/png")},
        )
        self.assertEqual(resp_domain.status_code, 500)
        self.assertEqual(resp_domain.json()["detail"], "persistence unavailable")

        app_runtime = FastAPI()
        app_runtime.include_router(
            create_pixel_art_router(pixel_art_uc=_UnexpectedFailUseCase(), logger=silent_logger)
        )
        resp_runtime = TestClient(app_runtime).post(
            "/api/pro/pixel-art/process",
            files={"file": ("hero.png", valid_png, "image/png")},
        )
        self.assertEqual(resp_runtime.status_code, 500)
        self.assertNotIn("sensitive internal detail", resp_runtime.json()["detail"])

    def test_static_pixel_art_js_served(self) -> None:
        app = create_pro_app(
            pro_output_dir=self.pro_output,
            free_output_dir=self.free_output,
            log_path=self.root / "pro.log",
            gemini_client=_UnconfiguredGemini(),
        )
        client = TestClient(app)
        response = client.get("/pro-static/pixel_art.js")
        self.assertEqual(response.status_code, 200)
        self.assertIn("javascript", response.headers.get("content-type", "").lower())
        self.assertIn("/api/pro/pixel-art/process", response.text)

    def test_process_endpoint_mounted_in_pro_app(self) -> None:
        app = create_pro_app(
            pro_output_dir=self.pro_output,
            free_output_dir=self.free_output,
            log_path=self.root / "pro.log",
            gemini_client=_UnconfiguredGemini(),
        )
        client = TestClient(app)
        self.assertEqual(client.get("/api/pro/pixel-art/options").status_code, 200)

        with patch(
            "pro_studio.infrastructure.pixel_art.bg_remover_adapter._load_rembg",
            side_effect=ImportError("mocked offline"),
        ), patch(
            "pro_studio.infrastructure.pixel_art.bg_remover_adapter._load_free_vision",
            side_effect=ImportError("mocked offline"),
        ):
            response = client.post(
                "/api/pro/pixel-art/process",
                files={"file": ("hero.png", _encode_png(_make_character_image(64)), "image/png")},
                data={"resolution": "32", "palette": "pico8", "animations": "idle,walk", "remove_bg": "true"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()["animations"].keys()), {"idle", "walk"})

    def test_repository_rejects_traversal_and_invalid_inputs(self) -> None:
        repo = FilesystemPixelArtRepository(self.pro_output)
        for bad_id in ("", "../etc", "not-a-uuid", "a/b"):
            with self.assertRaises(ProValidationError):
                repo.prepare_asset_dir(bad_id)
        asset_id = repo.allocate_asset_id()
        with self.assertRaises(ProValidationError):
            repo.public_url(asset_id, "../secret.txt")
        with self.assertRaises(ProValidationError):
            repo.public_url(asset_id, "evil.png")


if __name__ == "__main__":
    unittest.main()
