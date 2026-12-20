# Pixel Art 2D — Fase 1 MVP (Bloques A + C)

Objective: implementar el módulo Pro Pixel Art 2D (Fase 1: Bloques A + C) en `pro_studio/` + UI Pro, aislado del pipeline 3D y del submódulo Free (solo lectura).
Branch: `feat/pro-pixel-art-mvp` (desde `9546ae7`) | Delivery strategy: `ask-on-risk` | Test runner: `~/Hunyuan3D-2/venv/bin/python -m unittest discover -s tests`

## Specs

- **S1 (aislamiento estricto):** "NO modifiques nada dentro de hunyuan3d-local-studio/." "Aislamiento total: cero imports de Hunyuan3D, Blender, trimesh ni lógica 3D dentro del módulo Pixel Art. Solo Python + Pillow/NumPy." "Removedor de fondo: en Free no existe bg_remover_adapter.py; envolvé en pro_studio/infrastructure/ un adaptador desacoplado sobre studio/infrastructure/vision/segmenter.py (LocalForegroundSegmenter + decontaminate_alpha_edges) reutilizando free_bridge.py, con fallback limpio para tests unitarios sin torch/GPU."
- **S2 (Clean Architecture / Anti-Monolith):** "creá módulos dedicados (dominio/VOs, procesador de grilla/paleta/outline, animador procedural idle/walk/run, exportador spritesheet PNG + JSON, router FastAPI separado y pestaña/vista Pixel Art en la UI Pro con preview animado)."
- **S3 (Bloque A — limpieza y pixelado real):**
  - Alfa binario estricto con umbral configurable (`alpha_threshold`, default `128`).
  - Auto-crop y normalización de lienzo: recorte al sujeto + centrado en lienzo cuadrado con pivote en los pies (`bottom-center` para personajes, `center` para ítems).
  - Downscale a grilla real: resolución exacta (`16x16`, `32x32`, `64x64`, `128x128`) con cuantización espacial sin difuminado (`NEAREST` / muestreo por bloque dominante).
  - Cuantización de paleta: `8`, `16`, `32` o `64` colores o preset (`PICO-8`, `GameBoy`, `Endesga 32`, `SNES`); dithering `none` / `floyd-steinberg` / `bayer`.
  - Auto-Outline (1 px) opcional alrededor de la silueta (color negro `#000000` o tono más oscuro de la paleta).
- **S4 (Bloque C — animación procedural y empaquetado):**
  - `idle` (4 frames, 4 FPS): segmenta torso/cabeza (~65% superior), desplaza `0, +1, +1, 0` px en Y manteniendo pies fijos.
  - `walk` (4 frames, 8 FPS): piernas (~30% inferior) en mitad izquierda/derecha; alterna elevación `1-2 px` y desplazamiento lateral `±1 px` por paso con bobbing de `1 px` en el torso.
  - `run` (4 a 6 frames, 12 FPS): shear horizontal de `1 px` en torso superior, rebote vertical de `2 px`, zancada más amplia en piernas.
  - Exportación: `sprite_base.png` (`NxN` RGBA con alfa binario), `spritesheet.png` (Fila 0 `idle`, Fila 1 `walk`, Fila 2 `run`), `spritesheet.json` con estructura exacta:
    ```json
    {
      "meta": {
        "image": "spritesheet.png",
        "frame_width": 64,
        "frame_height": 64,
        "pivot": { "x": 0.5, "y": 1.0 },
        "palette_colors": 32
      },
      "animations": {
        "idle": { "row": 0, "frames": 4, "fps": 4, "loop": true },
        "walk": { "row": 1, "frames": 4, "fps": 8, "loop": true },
        "run":  { "row": 2, "frames": 4, "fps": 12, "loop": true }
      }
    }
    ```
- **S5 (API + UI):** `POST /api/pro/pixel-art/process`; "pestaña/vista Pixel Art en la UI Pro con preview animado" y zoom `image-rendering: pixelated` con reproductor `idle` / `walk` / `run` antes de descargar. "NO implementes todavía Bloques B (tipos item/tileset) ni D (normal maps/recolor)."
- **S6 (tests y cierre):** correr suite completa `~/Hunyuan3D-2/venv/bin/python -m unittest discover -s tests` con tests Pixel Art de alfa binario estricto, resolución exacta, cuantización, frames idle/walk/run, estructura del JSON y endpoints API. Actualizar `CONTEXT.md` con el estado real de Pixel Art Fase 1. "No hagas commit ni avances a B2 (MPFB2). Frená y pasame el resumen de tests."

## Tasks

- [ ] T1 (S2,S3) — domain: enums/VOs `PixelArtConfig`, paletas preset, ports Pixel Art + tests — route: inline
- [ ] T2 (S1,S3) — infrastructure: `bg_remover_adapter.py`, `pixel_cleaner.py`, `procedural_animator.py`, `spritesheet_packer.py`, repositorio + tests — route: inline
- [ ] T3 (S2,S4) — application: DTOs + `ProcessPixelArtUseCase` + tests — route: inline
- [ ] T4 (S5) — API: schemas + `pixel_art_routes.py` + wiring `app_factory.py` + tests endpoints — route: inline
- [ ] T5 (S5) — UI: pestaña/vista Pixel Art en `pro_index.html` + `pixel_art.js` + icono sprite + tests — route: inline
- [ ] T6 (S6) — suite completa y verificación submódulo limpio — route: inline
- [ ] T7 (S6) — actualizar `CONTEXT.md`; reporte final (sin commit, sin B2) — route: inline

## Log

### L1 — user request (verbatim, 2026-12-20)

Estamos en la rama feat/pro-pixel-art-mvp.
Leé únicamente CONTEXT.md y especificaci_n_m_dulo_pixel_art_pro.md (Fase 1 MVP: Bloques A + C).

Reglas estrictas:
- NO modifiques nada dentro de hunyuan3d-local-studio/.
- Aislamiento total: cero imports de Hunyuan3D, Blender, trimesh ni lógica 3D dentro del módulo Pixel Art. Solo Python + Pillow/NumPy.
- Removedor de fondo: en Free no existe bg_remover_adapter.py; envolvé en pro_studio/infrastructure/ un adaptador desacoplado sobre studio/infrastructure/vision/segmenter.py (LocalForegroundSegmenter + decontaminate_alpha_edges) reutilizando free_bridge.py, con fallback limpio para tests unitarios sin torch/GPU.
- Clean Architecture + Anti-Monolith: creá módulos dedicados (dominio/VOs, procesador de grilla/paleta/outline, animador procedural idle/walk/run, exportador spritesheet PNG + JSON, router FastAPI separado y pestaña/vista Pixel Art en la UI Pro con preview animado).
- NO implementes todavía Bloques B (tipos item/tileset) ni D (normal maps/recolor).

Al terminar:
1. Corré la suite completa con `~/Hunyuan3D-2/venv/bin/python -m unittest discover -s tests` (asegurando tests del módulo Pixel Art: alfa binario estricto, resolución exacta, cuantización, frames idle/walk/run, estructura del JSON y endpoints API).
2. Actualizá CONTEXT.md con el estado real de Pixel Art Fase 1.
3. No hagas commit ni avances a B2 (MPFB2). Frená y pasame el resumen de tests.

### Decisions & evidence

- Pro root only; `hunyuan3d-local-studio/` remains read-only. New module lives under `pro_studio/domain/pixel_art*.py`, `pro_studio/infrastructure/pixel_art/`, `pro_studio/application/pixel_art_dtos.py` + `use_cases/process_pixel_art.py`, `pro_studio/api/pixel_art_*.py`, `pro_studio/ui/{pro_index.html,pixel_art.js}`.
- Pixel Art background removal adapter lazily imports Free `LocalForegroundSegmenter`/`decontaminate_alpha_edges` via `ensure_free_submodule_on_path()` from `free_bridge.py`; default path is CPU-only (`allow_optional_hf_local=False`, no torch), injectable segmenter for unit tests, and pure Pillow/NumPy fallback if Free vision import is unavailable.
- Run frame count fixed at 4 frames (within spec "4 a 6") to match the provided JSON sample (`frames: 4`, 12 FPS).
- Bloques B (item/tileset types) and D (normal maps/recolor) intentionally excluded from Fase 1.
