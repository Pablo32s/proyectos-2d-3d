# CONTEXT — studio-3d-pro (Pro repo root)

## 1. Current Mission

Scaffold the private **Pro** repository (`studio-3d-pro`) in this root, consuming the public **Free** repo `hunyuan3d-local-studio/` strictly read-only (Git Submodule), execute Bloque B (`B1 game_creature` → `B2 game_humanoid` → `B3 AutoRig`), and implement the 2D Pro Pixel Art module (Fase 1: Bloques A + C) without modifying anything inside the submodule.

## 2. Repo Topology & Hard Rules

| Item | State |
| :--- | :--- |
| Root working dir | `/home/pabloponce/proyectos-2d-3d` |
| Pro git repo | `main` (protected principal) + `desarrollo` (single working branch synced with `main`); private GitHub remote (`origin`) configured; all merged `feat/*` branches deleted |
| Free checkout | Git submodule at `hunyuan3d-local-studio/` (`.gitmodules` → `https://github.com/Pablo32s/hunyuan3d-local-studio.git`), pinned @ `7a69456` |
| Free branch | Restored to pinned commit `7a69456` (`main` and `feat/fix-albedo-hunyuan3d-paint`, pushed to `origin/main`); zero tracked edits in submodule |
| Pro code | B1 game_creature + Pixel Art Fase 1 (Bloques A + C + hotfix `walk`/`run` + `static_only`) + Remove BG (`rembg` 2.0.86 CPU ONNX) + B2 Fase 1 Humanoide Modular (MPFB2) + Pro installer/launcher con reinicio limpio y anti-caché; **139/139 tests green** |
| Root `CONTEXT.md` | Updated after repo cleanup (completed `.md` specs removed, `main` + `desarrollo` branch layout) |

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
| **Pixel Art Fase 1** | `especificaci_n_m_dulo_pixel_art_pro.md` (Bloques A + C) | ✅ **Implemented and tested** (hotfix `walk`/`run` sin grieta central + `static_only` aplicados; suite completa **139/139 verde**) |
| **Remove BG Tool** | Standalone tab (`feat/pro-remove-bg-tool`) | ✅ **Implemented and tested** (merged @ `62992aa`; upgraded on `feat/pro-remove-bg-rembg`) |
| **Remove BG `rembg` Upgrade** | Cached CPU ONNX `rembg` 2.0.86 (`feat/pro-remove-bg-rembg`) | ✅ **Implemented and tested** (`14/14 tests green` in `tests/test_remove_bg.py`) |
| **Bloque B2 Fase 1 (Pro)** | MPFB2 body + builtin rig + GLB/FBX (merged @ `d5488ee`, spec doc removed) | ✅ **Implemented and smoke-tested** (`14/14 tests green` in `tests/test_humanoid.py`; real Blender 5.2.3 LTS smoke test passed) |
| **Pro Launcher & Anti-Cache** | `pro_studio/cli.py`, `pro_studio/launcher.py`, `pyproject.toml`, `app_factory.py` | ✅ **Implemented, installed & tested** (`studio-3d-pro` desktop/CLI launcher installed on port `8750`, clean restart + `PYTHONDONTWRITEBYTECODE=1` + `Cache-Control: no-store` + `?v=` cache-busting; `10/10` tests in `tests/test_pro_launcher.py`) |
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
- ✅ **Standalone Remove BG (`feat/pro-remove-bg-tool` merged @ `62992aa`, upgraded on `feat/pro-remove-bg-rembg`):**
  - `pro_studio/domain/pixel_art_ports.py`: defines `DEFAULT_REMBG_MODEL = "birefnet-general"`, `PIXEL_ART_REMBG_MODEL = "isnet-general-use"`, `SUPPORTED_REMBG_MODELS = ("birefnet-general", "isnet-general-use", "u2net")`, `REMBG_MODEL_PROFILES`, and `validate_rembg_model`.
  - `pro_studio/infrastructure/pixel_art/bg_remover_adapter.py`: lazy-imports `rembg` (verified `2.0.86` with `onnxruntime 1.31.1` / `CPUExecutionProvider` in `~/Hunyuan3D-2/venv`, supporting `birefnet-general`, `isnet-general-use`, `u2net`, and `u2net_human_seg`), caches ONNX sessions in memory behind a `threading.Lock` (shared between Pixel Art and Remove BG in `app_factory.py`), supports `alpha_matting` (`fg=240`, `bg=10`, `erode=10`) with safe retry without matting if `pymatting` fails, and eliminates silent fallback by returning `BackgroundRemovalOutcome(image, backend_used, model, alpha_matting, warning)` (`rembg:<model>` vs `fallback:border_color`).
  - `pro_studio/application/use_cases/remove_background.py`: `RemoveBackgroundUseCase` calls `remove_background_with_meta` when available, forwards `model` and `alpha_matting`, preserves original resolution and soft alpha (`autocrop=true` trims transparent margins), and returns `backend_used`, `model`, `alpha_matting`, and `warning`.
  - `pro_studio/infrastructure/remove_bg_repository.py`: UUID-safe persistence under `outputs/pro/remove-bg/<uuid>/<stem>_nobg.png`.
  - `pro_studio/api/remove_bg_routes.py`: `GET /api/pro/remove-bg/options` (default model, profiles, preview backdrops) and `POST /api/pro/remove-bg` accepting multipart `image`, `autocrop: bool = False`, `model: str = "birefnet-general"`, and `alpha_matting: bool = False`, returning `{asset_id, filename, png_url, width, height, autocropped, backend_used, model, alpha_matting, warning}` with 400/422/500 error mapping.
  - `pro_studio/ui/pro_index.html` + `pro_studio/ui/remove_bg.js`: independent "Remove BG" tab, pure vanilla JS IIFE, model selector, explicit `Alpha matting (fine hair/fur)` checkbox (`"true"`/`"false"`), `Auto-crop transparent margins` toggle, preview backdrop switcher (`checker`/`black`/`white`/`green`), visible `backend_used` badge, and fallback `warning` alert.
  - `tests/test_remove_bg.py`: 14 CPU-only tests (AST isolation, shared session cache, `alpha_matting` kwargs + safe retry, explicit `fallback:border_color` warning, invalid model rejection, options endpoint, full-res soft alpha, forwarded `model`/`alpha_matting`, `autocrop=true`, empty foreground 400, 400/422 validation, 500 error mapping, filename sanitization & UUID traversal guards, `GET /pro-static/remove_bg.js` HTTP 200 + mounted endpoint). `tests/test_pixel_art.py` patches `_load_rembg` in its two offline fallback tests so zero ONNX models download during unittest.
  - Full suite: **124/124 tests green in 1.271s**; `node --check pro_studio/ui/remove_bg.js` OK.
- ✅ **B2 Fase 1 — Humanoide Modular con MPFB2 (`feat/pro-humanoid-mpfb2`, endurecido para Godot 4 / Fase 2):**
  - Spec: B2 Fase 1 completed and merged (tracking doc removed; Fase 2 de packs de ropa/pelo y máscaras RGB pendiente en `B_pro_paso_b2_ensamblador_modular_humanoide_mpfb2.md`).
  - Dominio: `pro_studio/domain/humanoid.py` (`HumanoidMorphology` `0..1` + `height_m` `1.2..2.2`, `HumanoidRigType` con rigs estándar reales de `bl_ext.blender_org.mpfb` más `none`, `HumanoidTargetEngine`: `universal_glb`/`godot`/`unity`, `HumanoidSpec`, `HumanoidMetrics` con `warnings: tuple[str, ...] = ()` opcional) y `pro_studio/domain/humanoid_ports.py` (`HumanoidGeneratorPort`, `HumanoidRepositoryPort`).
  - Infraestructura: `pro_studio/infrastructure/blender/mpfb2_humanoid_worker.py` (invocado **sin** `--factory-startup` para descubrir `bl_ext.blender_org.mpfb`; pipeline modular de 5 etapas: 1. morfología → 2. hook Fase 2 para piel/ojos/pelo/ropa con helpers activos → 3. rig + hook transferencia de pesos → 4. horneado shape keys `apply_mix=True` + `Hide helpers` + limpieza `custom_shape`/huérfanos → 5. normalización física `Z = 0`/altura exacta con `transform_apply`, `Limit Total` 4 + `Normalize All` en `BONE_DEFORM`, validación `Principled BSDF` para glTF y export `.glb` con `export_def_bones=True` + `.fbx` opcional, emitiendo métricas JSON con `warnings`), `pro_studio/infrastructure/mpfb2_blender_adapter.py` y `pro_studio/infrastructure/humanoid_repository.py`.
  - Aplicación & API: `pro_studio/application/humanoid_dtos.py`, `pro_studio/application/use_cases/generate_humanoid.py`, `pro_studio/api/humanoid_schemas.py`, `pro_studio/api/humanoid_routes.py` montado en `pro_studio/api/app_factory.py` (`GET /api/pro/humanoid/options` y `POST /api/pro/humanoid/generate`, con `warnings: list[str]` opcional retrocompatible). Placeholder `POST /api/pro/game-humanoid` (HTTP 501) intacto.
  - UI: pestaña "Humanoid" en `pro_studio/ui/pro_index.html` y controlador IIFE Vanilla JS `pro_studio/ui/humanoid.js` (preselección automática de `Mixamo` + hint `SkeletonProfileHumanoid` al elegir `godot`, y visualización de `warnings`).
  - Verificación real (2026-12-22): AST check OK (cero `bpy`/`torch`/`hy3dgen`/`trimesh` fuera de `pro_studio/infrastructure/`), `node --check pro_studio/ui/humanoid.js` OK, `py_compile` OK; prueba real Blender 5.2 LTS (`rig_type=mixamo`, `target_engine=godot`, `height_m=1.75`): `exit=0`, `humanoid.glb` `934,260` bytes (`humanoid.fbx` `930,348` bytes), `verts=13380` (`POS_COUNT=14517`), `tris=26756`, `bones=52` deform (`SKIN_JOINTS=52`), `min_y=3.0e-10`, `max_y=1.7500002`, `JOINTS_1=False`, `ZERO_VERTS=0`, `MAX_SUM_ERR=1.23e-7`, transforms identidad, `warnings=[]`.
  - Submódulo restaurado al commit pineado `7a69456` (`main`; `0b48933` era ancestro estricto y no había cambios rastreados dentro). Suite completa verificada con `~/Hunyuan3D-2/venv/bin/python -B -m unittest discover -s tests -t .`: **139/139 tests green en 1.501s** (`create_pro_app()` + los 5 tests previamente bloqueados ahora verdes).
- ✅ **Pixel Art hotfix (`walk`/`run` sin grieta central + modo estático `static_only`):**
  - `pro_studio/infrastructure/pixel_art/procedural_animator.py`: reemplaza el corte rígido horizontal en `walk`/`run` por detección automática de silueta sobre el tercio inferior del canal alfa (`_detect_biped_silhouette` -> `(is_biped, split_x, legs_start_y)`).
    - **Modo compacto** (sin hueco central inferior hasta la base): `walk` usa rebote vertical + balanceo suave por filas (`_draw_row_sheared_region`); `run` usa inclinación progresiva hacia adelante por filas + *squash & stretch* anclado en la base (sin encoger el ancho) + rebote superior seguro. Cero grietas verticales centrales y cero aumento de componentes conexos.
    - **Modo bípedo** (hueco central claro que llega hasta el borde inferior): anima cada pierna con *row shear* progresivo anclado en la cadera (`dx=0` arriba) y elevación no positiva (`dy <= 0`) detrás del torso intacto/inclinado.
  - **Modo estático (`static_only: bool = False`) para props/ítems:** agregado como campo opcional en `PixelArtConfig`, respetado en `ProcessPixelArtUseCase` (omite `animator.generate`), `ProceduralAnimator.generate` (retorna `{}`), `SpriteSheetPacker.pack` (genera `spritesheet.png` `NxN` de 1 frame + `animations: {}` preservando el esquema exacto de `meta`), `POST /api/pro/pixel-art/process` (`static_only: bool = Form(False)`), y UI (`#pa-static-only` en `pro_index.html` + `pro_studio/ui/pixel_art.js`). Contratos previos preservados (`PixelArtConfig(generate_animations="")` y `animations=" , "` con `static_only=False` siguen dando error/HTTP 400).
  - **Tests (`tests/test_pixel_art.py`):** 4 tests CPU-only nuevos (`test_compact_silhouettes_walk_run_no_center_crack_or_split` para círculo y bloque compacto, `test_biped_silhouette_walk_run_keeps_torso_connected` para gaps de 2px/4px, `test_static_only_domain_animator_and_packer`, `test_process_endpoint_static_only_item_prop`) verificando continuidad de columna central, componentes 4-conexos `<= base`, y modo estático end-to-end. Verificado `node --check pro_studio/ui/pixel_art.js` OK.
- ✅ **Instalador, launcher con reinicio limpio y anti-caché (`studio-3d-pro`):**
  - `pro_studio/cli.py`: entrypoint en puerto `8750` (`PRO_PORT` / `PRO_HOST`). En cada lanzamiento (salvo `--no-restart`), detiene de forma segura únicamente instancias previas de Pro identificadas por PID file (`outputs/pro_studio.pid`) o puerto `8750` validando `cmdline` (`pro_studio.cli`, `app_pro:app`, `app_pro.py`, nunca Free en `8742`), exporta `PYTHONDONTWRITEBYTECODE=1`, genera token `PRO_CACHE_BUST` y abre `http://127.0.0.1:8750/?v=<token>` al responder `/health`.
  - `pro_studio/launcher.py` + `pro_studio/ui/app-icon.svg` + `pyproject.toml`: instalador multiplataforma (Linux/macOS/Windows) con `--install-shortcut` / `--uninstall-shortcut` y consola `studio-3d-pro` / `studio-3d-pro-install`. Instalado en `~/.local/share/applications/studio-3d-pro.desktop` (con `systemd-run --user --scope` y `-B`), `~/.local/share/icons/hicolor/scalable/apps/studio-3d-pro.svg` y `~/.local/bin/studio-3d-pro`.
  - `pro_studio/api/app_factory.py` + `app_pro.py`: middleware HTTP que envía `Cache-Control: no-store, no-cache, must-revalidate, max-age=0`, `Pragma: no-cache` y `Expires: 0` en `/`, `/free`, `/pro-static/*` y `/api/pro/*`, más inyección dinámica `?v=<boot>-<max_mtime_ns>` en `/pro-static/*.js` y `/pro-static/sprite.svg#...` en `pro_index.html`. Los pesos descargados en `~/.u2net/` y cachés de modelos HuggingFace/Hunyuan3D **no** se borran en cada apertura.
  - `tests/test_pro_launcher.py`: 10 tests cubriendo matching de cmdline, reinicio SIGTERM/SIGKILL, rechazo a matar procesos ajenos, install/uninstall Linux/macOS/Windows, resolución de venv, inyección de `?v=` y headers `no-store` en app montada.
- ✅ **Estado de git:** submódulo `hunyuan3d-local-studio/` restaurado al commit pineado `7a69456` sin modificar archivos internos; todas las ramas `feat/*` mergeadas en `main` (`77272c1`) y eliminadas.

## 6. Next Move (Hand-off)

Work on `desarrollo` and open a Pull Request into protected `main`. Remaining roadmap docs in root: `B_especificaci_n_de_modo_game_ready_y_arquitectura_pro.md` (§5), `B_pro_paso_b2_ensamblador_modular_humanoide_mpfb2.md` (Fase 2), `especificaci_n_m_dulo_pixel_art_pro.md` (Fase 2 + §7 prompt), and `hoja_de_ruta_maestra_free_y_pro.md` (A2, A4, B2 Fase 2, B3).
