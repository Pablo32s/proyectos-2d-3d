# CONTEXT — studio-3d-pro (Pro repo root)

## 1. Current Mission

Scaffold the private **Pro** repository (`studio-3d-pro`) in this root, consuming the public **Free** repo `hunyuan3d-local-studio/` strictly read-only (Git Submodule), execute Bloque B (`B1 game_creature` → `B2 game_humanoid` → `B3 AutoRig`), and implement the 2D Pro Pixel Art module (Fase 1: Bloques A + C) without modifying anything inside the submodule.

## 2. Repo Topology & Hard Rules

| Item | State |
| :--- | :--- |
| Root working dir | `/home/pabloponce/proyectos-2d-3d` |
| Pro git repo | Initialized — `main` @ `ad3b3a4`; private GitHub remote (`origin`) configured; active branch `feat/pro-humanoid-mpfb2` |
| Free checkout | Git submodule at `hunyuan3d-local-studio/` (`.gitmodules` → `https://github.com/Pablo32s/hunyuan3d-local-studio.git`), pinned @ `7a69456` |
| Free branch | Pinned commit `7a69456` (= `main` and `feat/fix-albedo-hunyuan3d-paint`, pushed to `origin/main`); submodule checkout is clean |
| Pro code | B1 game_creature + Pixel Art Fase 1 (Bloques A + C) + Remove BG standalone tool + **B2 Fase 1 Humanoide Modular (MPFB2)** (`pro_studio/domain/humanoid*.py`, `pro_studio/infrastructure/blender/mpfb2_humanoid_worker.py`, `pro_studio/infrastructure/mpfb2_blender_adapter.py`, `pro_studio/infrastructure/humanoid_repository.py`, `pro_studio/application/humanoid_dtos.py`, `pro_studio/application/use_cases/generate_humanoid.py`, `pro_studio/api/humanoid_*.py`, `pro_studio/ui/humanoid.js`, `tests/test_humanoid.py`); **118/118 tests green** |
| Root `CONTEXT.md` | Updated with B2 Fase 1 state |

### Hard Rules

- **`hunyuan3d-local-studio/` is the public Free submodule: read-only from Pro.** Never edit, format, commit, or move files inside it from the Pro layer.
- **Never move root `*.md` spec files into `hunyuan3d-local-studio/` without explicit user confirmation.**
- **Clean Architecture / Hexagonal:** `pro_studio/domain/` (immutable `frozen=True` VOs, Ports, Errors), `pro_studio/application/` (DTOs, Use Cases), `pro_studio/infrastructure/` (concrete adapters).
- **$0 local-only, RTX 3060 12 GB VRAM / 15 GB RAM:** lazy model loading + strict teardown.
- **TDD and zero regressions:** keep suites green; add mocked unit tests for each new Pro adapter.
- **Reuse Free adapters via read-only import** (`from studio...`) — never fork or copy them into `pro_studio/`.

## 3. Pipeline Isolation (from `PRO_VISION_GAME_ASSETS.md`)

Never mix pipelines or results: each category has incompatible math, topology, and output formats.

### Pro Operating Modes (`GAME_READY_SPEC` & Pixel Art)

| Mode | Source | Use | Output |
| :--- | :--- | :--- | :--- |
| `csg` | Free submodule | CAD pieces, keychains, logos, exact 90° edges | manifold `.stl` |
| `organic_print` | Free submodule | High-density collectible figures (3D print) | `.stl` / `.obj` + `.blend` |
| `game_creature` | **Pro** | Creatures, monsters, animals, props from 4 AI views | low-poly `.glb` + PBR (Albedo, Normal, AO) |
| `game_humanoid` | **Pro** | Modular human characters and teams | rigged `.glb` + RGB color masks |
| `pixel_art` | **Pro** | 2D Pro Pixel Art (Fase 1: Bloques A + C) | `sprite_base.png`, `spritesheet.png`, `spritesheet.json` |
| `remove_bg` | **Pro** | Standalone full-res background removal (soft alpha) | `<name>_nobg.png` |

### Isolated Asset Pipelines

- **3D Characters & Clothing (`game_humanoid`):** quads, standard rig, skinning, modular clothing layers, bone sockets, RGB Color-ID masks.
- **3D Objects / Props (`game_creature`):** optimized low/mid-poly, simple colliders, PBR textures, universal `.glb`.
- **2D Pixel Art (`pixel_art`, `especificaci_n_m_dulo_pixel_art_pro.md`):** strictly 2D, CPU-only (`Pillow` + `NumPy` + decoupled foreground remover adapter). Indexed palettes, binary alpha, auto-crop/pixel-snap, procedural `idle`/`walk`/`run` animation, `spritesheet.png` + `spritesheet.json`. **Zero 3D coupling:** never instantiate Hunyuan3D, Blender, `trimesh`, or consume 3D VRAM.

## 4. Execution Order & Status

| Step | Spec | Status |
| :--- | :--- | :--- |
| **Bloque A (Free)** | `A1` (Erosion + Paint), `A3` (Print prep) | ✅ Implemented in submodule @ `7a69456` |
| **Bloque B1 (Pro)** | `GAME_READY_SPEC` (`game_creature`) | ✅ Implemented (`71/71 tests green`) |
| **Pixel Art Fase 1** | `especificaci_n_m_dulo_pixel_art_pro.md` (Bloques A + C) | ✅ **Implemented and tested** (`25/25 tests green` in `tests/test_pixel_art.py`) |
| **Remove BG Tool** | Standalone tab (`feat/pro-remove-bg-tool`) | ✅ **Implemented and tested** (`8/8 tests green` in `tests/test_remove_bg.py`, total **104/104 tests green**) |
| **Bloque B2 Fase 1 (Pro)** | `odd/tasks/b2-humanoide-modular.md` (MPFB2 body + builtin rig + GLB/FBX) | ✅ **Implemented and smoke-tested** (`14/14 tests green` in `tests/test_humanoid.py`, total **118/118 tests green**; real Blender 5.2.3 LTS smoke test passed) |
| **Bloque B2 Fase 2 (Pro)** | `PRO_01_HUMANOID_MPFB2_SPEC` (wardrobe/hair packs + RGB color masks) | ⏳ **Future / not started** (`POST /api/pro/game-humanoid` stays HTTP 501) |

## 5. State of Play (Pixel Art Fase 1 MVP)

- ✅ **Domain & VOs (`pro_studio/domain/pixel_art.py`, `pixel_art_palettes.py`, `pixel_art_ports.py`):** resolutions `16`/`32`/`64`/`128`, asset categories (`character_side`, `character_topdown`, `item_prop`), palette presets (`pico8`, `gameboy`, `endesga32`, `snes`, `adaptive`), bayer/floyd-steinberg dithering, outlining options, animation specs (`idle`, `walk`, `run`).
- ✅ **Infrastructure (`pro_studio/infrastructure/pixel_art/`):**
  - `bg_remover_adapter.py`: decoupled wrapper around Free's `LocalForegroundSegmenter` + `decontaminate_alpha_edges` with CPU-only / offline fallback.
  - `pixel_cleaner.py`: strict binary alpha (`alpha >= threshold`), autocrop, exact grid normalization without blur, palette quantization, 1px outline.
  - `procedural_animator.py`: grid-preserving NumPy-based frame generation for `idle` (4 frames), `walk` (4 frames), and `run` (4 frames) with pivot-aware placement.
  - `spritesheet_packer.py`: packs `spritesheet.png` and Godot/Unity-ready `spritesheet.json` manifest.
  - `pixel_art_repository.py`: UUID-safe filesystem persistence under `outputs/pro/pixel-art/`.
- ✅ **Application, API & UI (`pro_studio/application/`, `pro_studio/api/pixel_art_*.py`, `pro_studio/ui/`):** `ProcessPixelArtUseCase`, DTOs, FastAPI endpoints `/api/pro/pixel-art/options` and `/api/pro/pixel-art/process`, UI tab in `pro_index.html`, and vanilla JS controller `pro_studio/ui/pixel_art.js` (zero dependencies; loads options, posts explicit `multipart/form-data`, pixelated base preview + `spritesheet.png`/`spritesheet.json` frame player for `idle`/`walk`/`run`, download links, safe error handling).
- ✅ **Testing (`tests/test_pixel_art.py`):** CPU-only `unittest` suite (no GPU, torch, or Hunyuan3D/Blender/trimesh imports) covering: AST isolation check, domain VO validation, strict binary alpha (`{0, 255}` with zeroed transparent RGB) and threshold boundary, autocrop/pivot placement, exact grid normalization (`16`/`32`/`64`/`128`), adaptive & preset palette quantization across `none`/`bayer`/`floyd-steinberg`, strictly 1px 4-connected outline (black and darkest palette color), procedural `idle`/`walk`/`run` frames with motion & palette preservation, `spritesheet.json` manifest schema & pixel-exact packing, CPU background-removal adapter/fallback, UUID path-traversal guards, FastAPI `/api/pro/pixel-art/options` + `/api/pro/pixel-art/process` (valid, `remove_bg=false`, 400 validation errors, 422 missing file, 500 error mapping, and `create_pro_app` mount), and `GET /pro-static/pixel_art.js` (HTTP 200). **All 96 tests passing (71 previous + 25 new Pixel Art tests) in 1.137s.**
- ℹ️ **Known edge case:** FastAPI `Form("idle,walk,run")` treats an empty multipart field `animations=""` as omitted and falls back to `"idle,walk,run"` (HTTP 200), while blank/comma-only (`" , "`) or unknown animation names (`"jump"`) return HTTP 400.
- ✅ **Standalone Remove BG (`feat/pro-remove-bg-tool`):**
  - `pro_studio/application/use_cases/remove_background.py`: `RemoveBackgroundUseCase`, `RemoveBackgroundCommand`, `RemoveBackgroundResult`, `autocrop_soft_alpha`, `sanitize_output_filename`. Reuses `BackgroundRemovalPort` (shared `FreeForegroundRemoverAdapter` instance in `app_factory.py`), preserves original resolution and soft alpha, crops only when `autocrop=true`.
  - `pro_studio/infrastructure/remove_bg_repository.py`: UUID-safe persistence under `outputs/pro/remove-bg/<uuid>/<stem>_nobg.png`.
  - `pro_studio/api/remove_bg_routes.py`: `POST /api/pro/remove-bg` accepting multipart `image` and `autocrop: bool = False`, returning `{asset_id, filename, png_url, width, height, autocropped}` with 400/422/500 error mapping.
  - `pro_studio/ui/pro_index.html` + `pro_studio/ui/remove_bg.js`: independent "Remove BG" tab, pure vanilla JS IIFE, `Auto-crop transparent margins` toggle, checkerboard PNG preview, size stats, and download button.
  - `tests/test_remove_bg.py`: 8 CPU-only tests (AST isolation, full-res soft alpha, `autocrop=true`, empty foreground 400, 400/422 validation, 500 error mapping, filename sanitization & UUID traversal guards, `GET /pro-static/remove_bg.js` HTTP 200 + mounted endpoint).
  - Full suite: **104/104 tests green in 1.167s** (`71` previous + `25` Pixel Art + `8` Remove BG); `node --check pro_studio/ui/remove_bg.js` OK.
- ✅ **B2 Fase 1 — Humanoide Modular con MPFB2 (`feat/pro-humanoid-mpfb2`):**
  - Spec: `odd/tasks/b2-humanoide-modular.md` (Fase 1 implementada; Fase 2 de packs de ropa/pelo y máscaras RGB documentada como futuro).
  - Dominio: `pro_studio/domain/humanoid.py` (`HumanoidMorphology` `0..1` + `height_m` `1.2..2.2`, `HumanoidRigType` con rigs estándar reales de `bl_ext.blender_org.mpfb` más `none`, `HumanoidTargetEngine`: `universal_glb`/`godot`/`unity`, `HumanoidSpec`, `HumanoidMetrics`) y `pro_studio/domain/humanoid_ports.py` (`HumanoidGeneratorPort`, `HumanoidRepositoryPort`).
  - Infraestructura: `pro_studio/infrastructure/blender/mpfb2_humanoid_worker.py` (invocado **sin** `--factory-startup` para descubrir la extensión `bl_ext.blender_org.mpfb`, chequea `addon_utils.check` antes de `enable`, hornea shape keys con `apply_mix=True`, normaliza cuerpo visible con pies en `Z = 0` y altura exacta `height_m`, aplica `HumanService.add_builtin_rig`, aplica modificador `Hide helpers` preservando `Armature`/pesos, exporta `humanoid.glb` y `humanoid.fbx` opcional, y emite métricas JSON), `pro_studio/infrastructure/mpfb2_blender_adapter.py` (`Mpfb2BlenderAdapter` con `--python-exit-code 1`, timeout configurable, detección de disponibilidad de Blender/MPFB2 y mapeo de errores limpios) y `pro_studio/infrastructure/humanoid_repository.py` (UUID-safe en `outputs/pro/humanoids/<uuid>/`).
  - Aplicación & API: `pro_studio/application/humanoid_dtos.py`, `pro_studio/application/use_cases/generate_humanoid.py`, `pro_studio/api/humanoid_schemas.py`, `pro_studio/api/humanoid_routes.py` montado en `pro_studio/api/app_factory.py` (`GET /api/pro/humanoid/options` y `POST /api/pro/humanoid/generate`). El placeholder `POST /api/pro/game-humanoid` (HTTP 501) permanece intacto para no romper contratos/tests B1.
  - UI: pestaña "Humanoid" actualizada en `pro_studio/ui/pro_index.html` y controlador IIFE Vanilla JS `pro_studio/ui/humanoid.js` (sliders de morfología con lectura numérica, selector de rig y motor, checkbox de FBX, disponibilidad/estado/errores, métricas y descargas `.glb`/`.fbx` sin librerías externas).
  - Tests (`tests/test_humanoid.py`): 14 tests 100% CPU-only con fake de `HumanoidGeneratorPort` (AST isolation cero `bpy`/`torch`/`hy3dgen`/`trimesh`, VOs de dominio, guardas anti-traversal, adaptador subproceso con fake runner, endpoints `GET /options` y `POST /generate` 200/400/422/500/503, `GET /pro-static/humanoid.js` 200, placeholder 501 intacto).
  - Verificación real: `node --check pro_studio/ui/humanoid.js` OK; suite completa **118/118 tests green in 1.271s** (`104` previos + `14` Humanoid); smoke test real contra Blender 5.2.3 LTS + `bl_ext.blender_org.mpfb` (`game_engine`, `height_m=1.80`): `exit=0`, `humanoid.glb` `933,252` bytes, `verts=13380`, `tris=26756`, `bones=53`, glTF 2.0 válido (`1` mesh, `1` skin, `53` joints, `min_y=0`, `height_y=1.8`), directorio temporal en `/tmp` eliminado.
- 🛑 **Stop condition respected:** No commit made, `hunyuan3d-local-studio/` untouched.

## 6. Next Move (Hand-off)

Review diff on `feat/pro-humanoid-mpfb2`, test the live "Humanoid" tab in `app_pro.py` (Ctrl+Shift+R if cached), and commit when approved. Phase 2 (wardrobe/hair packs + RGB team Color-ID masks) remains deferred until explicitly requested.
