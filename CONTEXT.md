# CONTEXT — studio-3d-pro (Pro repo root)

## 1. Current Mission

Scaffold the private **Pro** repository (`studio-3d-pro`) in this root, consuming the public **Free** repo `hunyuan3d-local-studio/` strictly read-only (Git Submodule), execute Bloque B (`B1 game_creature` → `B2 game_humanoid` → `B3 AutoRig`), and implement the 2D Pro Pixel Art module (Fase 1: Bloques A + C) without modifying anything inside the submodule.

## 2. Repo Topology & Hard Rules

| Item | State |
| :--- | :--- |
| Root working dir | `/home/pabloponce/proyectos-2d-3d` |
| Pro git repo | Initialized — `main` @ `ad3b3a4`; private GitHub remote (`origin`) configured; active branch `feat/pro-remove-bg-tool` |
| Free checkout | Git submodule at `hunyuan3d-local-studio/` (`.gitmodules` → `https://github.com/Pablo32s/hunyuan3d-local-studio.git`), pinned @ `7a69456` |
| Free branch | Pinned commit `7a69456` (= `main` and `feat/fix-albedo-hunyuan3d-paint`, pushed to `origin/main`); submodule checkout is clean |
| Pro code | B1 game_creature + Pixel Art Fase 1 (Bloques A + C) + **Remove BG standalone tool** (`pro_studio/application/use_cases/remove_background.py`, `pro_studio/infrastructure/remove_bg_repository.py`, `pro_studio/api/remove_bg_routes.py`, `pro_studio/ui/remove_bg.js`, `tests/test_remove_bg.py`); **104/104 tests green** |
| Root `CONTEXT.md` | Updated with Remove BG tool state |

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
| **Bloque B2 (Pro)** | `PRO_01_HUMANOID_MPFB2_SPEC` (`game_humanoid`) | ❌ **Not started** (Prerequisite: B1 close-out) |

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
- 🛑 **Stop condition respected:** No commit made, no advancement to B2 (MPFB2), `hunyuan3d-local-studio/` untouched.

## 6. Next Move (Hand-off)

Test the live "Remove BG" tab in `app_pro.py` (Ctrl+Shift+R if cached), review diff on `feat/pro-remove-bg-tool`, and commit when approved. Do not start Bloque B2 (`PRO_01_HUMANOID_MPFB2_SPEC`) until explicitly requested.
