"""Bloque C sprite-sheet packer: single spritesheet.png + Godot/Unity-ready manifest JSON."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PIL import Image

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.pixel_art import DEFAULT_ANIMATION_SPECS, PixelArtConfig


@dataclass(frozen=True)
class PackedSpriteSheet:
    """In-memory outputs of the packer ready to be persisted by the repository."""

    base_image: Image.Image
    spritesheet_image: Image.Image
    manifest: dict[str, Any]


class SpriteSheetPacker:
    """Implements Pro's ``SpriteSheetPackerPort``."""

    def pack(
        self,
        *,
        base_sprite: Image.Image,
        frames: dict[str, list[Image.Image]],
        config: PixelArtConfig,
    ) -> PackedSpriteSheet:
        if not isinstance(config, PixelArtConfig):
            raise ProValidationError("SpriteSheetPacker requires a PixelArtConfig.")
        if not isinstance(base_sprite, Image.Image):
            raise ProValidationError("SpriteSheetPacker requires a PIL Image base sprite.")
        n = config.size
        base_image = base_sprite.convert("RGBA")
        if base_image.size != (n, n):
            raise ProValidationError(
                f"Base sprite must be {n}x{n} (got {base_image.size[0]}x{base_image.size[1]})."
            )
        if not isinstance(frames, dict):
            raise ProValidationError("Animation frames must be a mapping animation -> frames list.")

        ordered_names = list(config.generate_animations)
        if config.static_only or not ordered_names:
            manifest: dict[str, Any] = {
                "meta": {
                    "image": "spritesheet.png",
                    "frame_width": n,
                    "frame_height": n,
                    "pivot": dict(config.pivot),
                    "palette_colors": int(config.palette_colors),
                },
                "animations": {},
            }
            return PackedSpriteSheet(
                base_image=base_image,
                spritesheet_image=base_image.copy(),
                manifest=manifest,
            )

        normalized: list[tuple[str, Any, list[Image.Image]]] = []
        max_frames = 0
        for name in ordered_names:
            animation_frames = frames.get(name.value)
            if not isinstance(animation_frames, list) or not animation_frames:
                raise ProValidationError(
                    f"Missing frames for generated animation '{name.value}'."
                )
            spec = DEFAULT_ANIMATION_SPECS[name]
            if len(animation_frames) != spec.frames:
                raise ProValidationError(
                    f"Animation '{name.value}' must have {spec.frames} frames (got {len(animation_frames)})."
                )
            normalized_frames: list[Image.Image] = []
            for index, frame in enumerate(animation_frames):
                if not isinstance(frame, Image.Image):
                    raise ProValidationError(
                        f"Frame {index} of animation '{name.value}' must be a PIL Image."
                    )
                rgba = frame.convert("RGBA")
                if rgba.size != (n, n):
                    raise ProValidationError(
                        f"Frame {index} of animation '{name.value}' must be {n}x{n}."
                    )
                normalized_frames.append(rgba)
            max_frames = max(max_frames, len(normalized_frames))
            normalized.append((name.value, spec, normalized_frames))

        sheet_width = n * max_frames
        sheet_height = n * len(normalized)
        spritesheet = Image.new("RGBA", (sheet_width, sheet_height), (0, 0, 0, 0))
        animations_manifest: dict[str, dict[str, Any]] = {}
        for row, (animation_name, spec, animation_frames) in enumerate(normalized):
            for column, frame in enumerate(animation_frames):
                spritesheet.paste(frame, (column * n, row * n))
            animations_manifest[animation_name] = {
                "row": row,
                "frames": int(spec.frames),
                "fps": int(spec.fps),
                "loop": bool(spec.loop),
            }

        manifest: dict[str, Any] = {
            "meta": {
                "image": "spritesheet.png",
                "frame_width": n,
                "frame_height": n,
                "pivot": dict(config.pivot),
                "palette_colors": int(config.palette_colors),
            },
            "animations": animations_manifest,
        }
        return PackedSpriteSheet(
            base_image=base_image,
            spritesheet_image=spritesheet,
            manifest=manifest,
        )


__all__ = ["PackedSpriteSheet", "SpriteSheetPacker"]
