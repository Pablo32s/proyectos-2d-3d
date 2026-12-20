# CONTEXT — studio-3d-pro (Pro repo root)

## 1. Current Mission

Scaffold the private **Pro** repository (`studio-3d-pro`) in this root, consuming the public **Free** repo `hunyuan3d-local-studio/` strictly read-only (Git Submodule), then execute Bloque B (`B1 game_creature` → `B2 game_humanoid` → `B3 AutoRig`) without modifying anything inside the submodule.

## 2. Repo Topology & Hard Rules

| Item | State |
| :--- | :--- |
| Root working dir | `/home/pabloponce/proyectos-2d-3d` |
| Pro git repo | Initialized — `main` @ `ad3b3a4`; **private GitHub remote (`origin`) already configured and pushed** (user-confirmed 2026-12-20); active branch `feat/b1-game-ready-pro` (B1 files present in working tree, not yet committed); root `*.md` specs committed |
| Free checkout | Git submodule at `hunyuan3d-local-studio/` (`.gitmodules` → `https://github.com/Pablo32s/hunyuan3d-local-studio.git`), pinned @ `7a69456` |
| Free branch | Pinned commit `7a69456` (= `main` and `feat/fix-albedo-hunyuan3d-paint`, pushed to `origin/main`); `desarrollo` @ `0b48933` (6 commits behind); submodule checkout is on branch `feat/fix-albedo-hunyuan3d-paint` |
| Free working tree | Clean |
| Pro code | B1 implemented on `feat/b1-game-ready-pro` (uncommitted working tree): `app_pro.py`, `pro_studio/` (`domain/`, `application/`, `infrastructure/`, `api/`, `ui/pro_index.html`), `assets/{base_meshes,wardrobe}/.gitkeep`, `tests/`, `requirements-pro.txt`; Pro suite 71/71 green |
| Root `CONTEXT.md` | Committed in `ad3b3a4`; updated 2026-12-20 with remote + real B1 state |

### Hard Rules

- **`hunyuan3d-local-studio/` is the public Free submodule: read-only from Pro.** Never edit, format, commit, or move files inside it from the Pro layer. Improvements to shared capabilities are made in the Free repo, then Pro syncs with `git submodule update --remote --merge`.
- **Never move root `*.md` spec files into `hunyuan3d-local-studio/` without explicit user confirmation.**
- **Clean Architecture / Hexagonal:** `pro_studio/domain/` (immutable `frozen=True` VOs, Ports, Errors), `pro_studio/application/` (DTOs, Use Cases), `pro_studio/infrastructure/` (concrete adapters). New tool/library = dedicated adapter module (~150–450 lines). Do not grow `api.py`, `app.js`, `setup_blender_projection.py`, `engine_adapter.py`, or `retopo_core.cpp`.
- **$0 local-only, RTX 3060 12 GB VRAM / 15 GB RAM:** lazy model loading + strict teardown (`del`, `gc.collect()`, `torch.cuda.empty_cache()`, `torch.cuda.ipc_collect()`) before loading the next model. Conflicting dependencies go in a separate `venv` invoked via `subprocess`.
- **TDD and zero regressions:** keep Free suites green; add mocked unit tests for each new Pro adapter.
- **Reuse Free adapters via read-only import** (`from studio...`) — never fork or copy them into `pro_studio/`.

## 3. Pipeline Isolation (from `PRO_VISION_GAME_ASSETS.md`)

Never mix pipelines or results: each category has incompatible math, topology, and output formats. Modes with incompatible options never share a single form; the UI separates modes into isolated tabs/forms.

### Pro Operating Modes (`GAME_READY_SPEC`)

| Mode | Source | Use | Output |
| :--- | :--- | :--- | :--- |
| `csg` | Free submodule | CAD pieces, keychains, logos, exact 90° edges | manifold `.stl` |
| `organic_print` | Free submodule | High-density collectible figures (3D print) | `.stl` / `.obj` + `.blend` |
| `game_creature` | **Pro** | Creatures, monsters, animals, props from 4 AI views | low-poly `.glb` + PBR (Albedo, Normal, AO) |
| `game_humanoid` | **Pro** | Modular human characters and teams (interchangeable clothing + shared rig) | rigged `.glb` + RGB color masks |

### Isolated Asset Pipelines

- **3D Characters & Clothing (`game_humanoid`):** quads, standard rig (Mixamo / Rigify Game → Mixamo / Unity Humanoid / Godot Skeleton3D compatible), skinning, modular clothing layers, bone sockets, RGB Color-ID masks (R=primary, G=secondary, B=accent). Base Mesh + wardrobe live in `assets/`.
- **3D Objects / Props (`game_creature`):** optimized low/mid-poly (creature/animal ≈ 10–12k tris, prop ≈ 3–4k tris), simple colliders, PBR textures, universal `.glb` (Y-up, meters, pivot `(0,0,0)`, Normal OpenGL `+Y`).
- **2D Pixel Art (separate Pro module, `especificaci_n_m_dulo_pixel_art_pro.md`):** strictly 2D, CPU-only (`Pillow` + `NumPy` + lightweight background remover). Indexed palettes, binary alpha, auto-crop/pixel-snap, procedural `idle`/`walk`/`run` animation, `spritesheet.png` + `spritesheet.json`. **Zero 3D coupling:** never instantiate Hunyuan3D, Blender, `trimesh`, or consume 3D VRAM.

Shared base capabilities (shape generation, 4-view prep, retopo, Paint, Blender bridge) come only from the Free submodule through read-only imports; Pro-specific logic lives in `pro_studio/`.

## 4. Execution Order (from `hoja_de_ruta_maestra_free_y_pro.md`)

Strict order: finish Bloque A in Free first so Pro inherits it via the submodule, then run Bloque B in Pro.

### Bloque A — Free (`hunyuan3d-local-studio`)

| Step | Spec | Adds | Status (audit 2026-12-20) |
| :--- | :--- | :--- | :--- |
| **A1** | `PAINT_UPGRADE_SPEC` (= root `A_especificaci_n_fase_1_y_2_fix_albedo_hunyuan3d_paint.md`) | `FallbackAlbedo` erosion fix + optional Hunyuan3D-Paint | ✅ **Implemented & committed** (`14cdcc1`, `a8d1bae`, `67e80a3`, `676d526`, `f12da47`; in `main` @ `7a69456`) |
| **A2** | `FREE_01_UV_AND_UPSCALING_SPEC.md` | C++ UV unwrap with `xatlas` + optional 2x/4x `Real-ESRGAN` upscaling | ❌ **Not started** — spec file absent; no `xatlas`/`Real-ESRGAN` code in repo |
| **A3** | `FREE_02_PRINT3D_PREP_SPEC.md` | Print prep: flat base, hollowing with drainage, cut with joints (`trimesh` / `PyMeshFix` / `manifold3d`) | 🟡 **Partial** — FDM/SLA profiles + flat base committed in `7a69456`; hollowing/drainage/cut-with-joints NOT implemented |
| **A4** | `FREE_03_FACE_PRECISION_SPEC.md` | High-precision 3D face reconstruction (`MICA` / `HRN` in isolated `venv`) + Blender fusion | ❌ **Not started** — spec file absent; no `MICA`/`HRN` code in repo |

### Bloque B — Pro (`studio-3d-pro`, private)

| Step | Spec file at root | Status |
| :--- | :--- | :--- |
| **B1** | `B_especificaci_n_de_modo_game_ready_y_arquitectura_pro.md` (= `GAME_READY_SPEC`) | ✅ **Implemented (Fase 1 + Fase 2, uncommitted on `feat/b1-game-ready-pro`)** — private GitHub remote configured & pushed; `app_pro.py` + `pro_studio/` (`domain/`, `application/`, `infrastructure/`, `api/`, `ui/`) with 4 isolated modes and `game_creature` pipeline (4-view prep → Hunyuan3D-2mv → `quad_cpp` → albedo projection → Cycles CPU PBR Normal/AO bake → GLB + optional FBX); `game_humanoid` is a 501 placeholder reserved for B2; **71/71 tests green**. Pending: work-unit commit; real headless Blender bake (T7) not re-run in final verification |
| **B2** | `B_pro_paso_b2_ensamblador_modular_humanoide_mpfb2.md` (= `PRO_01_HUMANOID_MPFB2_SPEC`) | ❌ **Not started** (prerequisite: B1) |
| **B3** | `PRO_02_AUTORIG_UNIRIG_SPEC.md` | ❌ **Not started** — spec file not present in repo |
| (isolated pipeline) | `especificaci_n_m_dulo_pixel_art_pro.md` | ❌ **Not started** — 2D-only module |

B1 internal order (`GAME_READY_SPEC` §6): Phase 1 create `studio-3d-pro`, mount submodule, raise `app_pro.py`; Phase 2 `game_creature`; Phase 3 `game_humanoid` (detailed in B2 with MPFB2). B3 adds `UniRig` auto-rigging for non-human creatures.

## 5. State of Play

### Pro repo — B1 state (2026-12-20)

- ✅ `git init` + initial commits on `main` (`d559fbe`, `ad3b3a4`): root specs, `.gitignore`, `CONTEXT.md`, and Free submodule pinned at `7a69456`.
- ✅ **Private GitHub remote (`origin`) configured and pushed** (user-confirmed).
- ✅ Branch `feat/b1-game-ready-pro` holds the B1 implementation (currently uncommitted working tree; Free submodule untouched/clean):
  - `app_pro.py` + `pro_studio/api/` (`app_factory.py`, `pro_routes.py`, `schemas.py`): FastAPI app composed on top of Free's `create_app()` read-only (outputs/logs redirected to Pro-owned `outputs/free/`), isolated `/api/pro/*` router, `/pro-static`, `/free`, Pro shell at `/`.
  - `pro_studio/domain/` (immutable VOs, presets, prompt templates, ports, errors), `pro_studio/application/` (DTOs + prompt/game_creature use cases), `pro_studio/infrastructure/` (Free read-only adapters, stdlib Gemini client, Blender runner/albedo/bake adapters, headless `blender_game_creature.py`, B2 `blender_game_humanoid.py` stub), `pro_studio/ui/pro_index.html` + `sprite.svg`.
  - `assets/base_meshes/`, `assets/wardrobe/` (`.gitkeep` only; content arrives in B2), `requirements-pro.txt` (`-r hunyuan3d-local-studio/requirements.txt`, no extra deps).
  - `tests/`: **71/71 green** — `test_pro_domain.py`, `test_prompt_templates.py`, `test_game_creature_use_case.py`, `test_infrastructure_adapters.py`, `test_gemini_client.py`, plus new `test_pro_api.py` covering Pro FastAPI routes (`/api/pro/health`, `/presets`, `/progress`, `/generate-prompt`, `/generate-turnaround`, `/game-creature`, `/game-humanoid` 501, `/`, `/free`, `/pro-static`).
- ⏳ Pending at this stop point: work-unit commit(s) on `feat/b1-game-ready-pro`; real end-to-end headless Blender bake (checklist T7) not executed in this final verification pass.
- ℹ️ `pytest` is not installed in `~/Hunyuan3D-2/venv`; the suite runs natively with `python -m unittest discover -s tests -v`, or with `pytest` loaded from an isolated `--target` directory (no venv or submodule mutation).

### Free submodule — audit evidence (2026-12-20)

✅ **Accomplished (committed on `main` @ `7a69456`):**
- **A1 Phase 1 — Erosion:** pure-NumPy `projection/mesh_graph.py` (`erode_valid_vertex_mask`, `diffuse_colors_along_edges`), `DEFAULT_FALLBACK_ERODE_RINGS = 2` in `projection/config.py`, `FALLBACK_ERODE_RINGS = 2` in `setup_blender_projection.py` + `--fallback-erode-rings` CLI flag, wiring in `projection/vertex_attributes.py`, unit test in `tests/test_blender_image_math.py` (`14cdcc1`).
- **A1 Phase 2 — Hunyuan3D-Paint:** `TextureMode` (`blender_4view` / `hunyuan_paint`) in `studio/domain/value_objects.py`, `TextureGeneratorPort.paint_mesh` in `studio/domain/ports.py`, `PAINT_MODEL_CONFIG` + `resolve_local_paint_model_path` in `studio/infrastructure/hunyuan/variants.py`, lazy fp16 `HunyuanPaintAdapter` with `enable_model_cpu_offload()` + VRAM/RAM teardown in `paint_adapter.py`, wiring in `dtos.py` / `generate_model.py` / `routes_generation.py` / `schemas.py`, `"Texturizado"` selector in `index.html` + `static/js/` (`app.js` untouched), `tests/test_paint_adapter.py` (`a8d1bae`, `67e80a3`, `676d526`, `f12da47`). Real RTX 3060 benchmarks recorded in submodule `CONTEXT.md` (Gengar `6b2e38d8`, Woman+Dog `1de0a615`, zero OOM).
- **A3 print profiles + flat base (`7a69456`):** `PrintProfile` / `PrintConfig` VOs in `studio/domain/value_objects.py`, pure `studio/infrastructure/retopo/print_preparer.py` (`prepare_mesh_for_print`: Z_min=0 floor align, non-destructive normals/holes repair, flat elliptical base `Z ∈ [0, base_thickness_mm]` with `0.6 mm` insertion shift, `manifold3d` exact watertight union with concatenation fallback warning, FDM watertight check, SLA density preservation), wiring in `dtos.py` / `generate_model.py` / `web/routes_generation.py` / `web/schemas.py`, UI `"Impresión 3D"` selector + base checkbox in `index.html` + `static/js/` (`app.js` untouched), `tests/test_print_preparer.py` (15 tests). **Gap vs roadmap A3 row:** hollowing with drainage and cut-with-joints are NOT implemented.
- **Projection tuning (`7a69456`):** `projection/config.py` (`DEFAULT_BIAS_FRONT 1.95 → 1.45`, `DEFAULT_GRAZING_MIN/MAX 0.16/0.38 → 0.28/0.52`), `projection/uv_alignment.py` (2D edge-density guard `0.22 → 0.30`), matching `tests/test_blender_projection.py` assertion, `.gitignore` adds `.atl/` and `.engram/`.
- Submodule test baseline recorded in its `CONTEXT.md` / ODD logs: `test_app.py` 12/12, fast suite 90/90, `tests/test_print_preparer.py` 15/15, `tests/test_blender_projection.py` 13/13. *(Documented evidence; not re-run during this read-only audit to avoid writing inside the submodule.)*

⏳ **In Progress:** None — Free working tree is clean.

🛑 **Blockers / open decisions:**
- B1 changes on `feat/b1-game-ready-pro` are uncommitted (stopped at B1 verification per user instruction; remote `origin` already configured/pushed).
- `desarrollo` @ `0b48933` is 6 commits behind `main` @ `7a69456`; decide whether to fast-forward/merge `desarrollo` (the submodule is pinned to `7a69456`).
- A2 and A4 spec files (`FREE_01_*`, `FREE_03_*`) and B3 spec (`PRO_02_*`) do not exist yet; only referenced in the roadmap.
- A3 roadmap scope still missing: hollowing with drainage + cut with joints (needs `FREE_02_PRINT3D_PREP_SPEC.md` written or scope confirmed).

## 6. Reusable Free Adapters for Pro (read-only imports)

| Capability | Free module | Reuse notes |
| :--- | :--- | :--- |
| **Background removal / segmentation** (also for Pixel Art 2D) | `studio/infrastructure/vision/segmenter.py` — `LocalForegroundSegmenter` (`ForegroundSegmenterPort`), `extract_foreground_mask`, `decontaminate_alpha_edges`, `compose_on_neutral_gray`; `HunyuanEngine.rembg` in `studio/infrastructure/hunyuan/engine_adapter.py` | The `bg_remover_adapter.py` named in the Pixel Art spec **does not exist** in Free. Use `LocalForegroundSegmenter` and pass a `rembg_fn` (e.g. `hy3dgen.rembg.BackgroundRemover` via `HunyuanEngine.rembg`, or optional local RMBG-2.0/BiRefNet via `STUDIO_LOCAL_SEGMENTER_DIR`). `segmenter.py` top-level imports only `cv2`/`numpy`/`PIL`; `torch` loads lazily inside the optional loader. |
| **Hunyuan3D-Paint texturing** | `studio/infrastructure/hunyuan/paint_adapter.py` — `HunyuanPaintAdapter` (`TextureGeneratorPort`); `variants.py` — `PAINT_MODEL_CONFIG`, `resolve_local_paint_model_path` | Lazy fp16 + CPU offload + teardown. Reusable for `game_creature` texture step (`GAME_READY_SPEC`: "o Hunyuan3D-Paint si está activo"). |
| **Hunyuan3D shape generation** | `studio/infrastructure/hunyuan/engine_adapter.py` — `HunyuanEngine`; `variants.py` — `MODEL_VARIANTS` | Base / mini / mv / CSG variants. Top-level imports `torch`/`trimesh`/`PIL`. |
| **4-view preparation** (split / normalize / delight) | `studio/application/use_cases/prepare_views.py` — `PrepareViewsUseCase`; `vision/{normalizer,delighter,image_loader}.py`; `multiview/{manual_adapter,turnaround_adapter,local_mv_adapter}.py` | 1024×1024 RGBA contract (860 px subject height, 82 px margins), 2×2 turnaround split with 8 px guard. Needed by `game_creature`. |
| **Headless Blender + projection** | `studio/infrastructure/blender/blender_adapter.py` — `BlenderHeadlessAdapter` (`BlenderExporterPort`), `find_blender_binary`; `setup_blender_projection.py` + `projection/` | `find_blender_binary()` checks `BLENDER_BIN`, `PATH`, `~/.local/bin/blender` (verified Blender 5.2.3 LTS). Subprocess-based, zero VRAM; reuse the same detection + invocation pattern in Pro Blender scripts. |
| **Retopology** | `studio/infrastructure/retopo/` — `CppRetopoBridge`, `CompositeRetopologizer`, `PyMeshLabCleaner`, `ExternalCliRetopoAdapter`, `mesh_exporter.py` (`polygonal_to_trimesh`, `export_polygonal_mesh`), `scale_normalizer.py` | C++ `libmesh_retopo.so` via `ctypes`. `quad_cpp` low-poly pass for `game_creature` (`crease_angle_deg = 180.0`). |
| **Print prep** (for `organic_print`) | `studio/infrastructure/retopo/print_preparer.py` — `prepare_mesh_for_print`; VOs `PrintConfig` / `PrintProfile` | Available on `main` @ `7a69456` (flat base + FDM/SLA profiles only). |
| **Storage / bundle** | `studio/infrastructure/storage/filesystem_repo.py` — `FilesystemModelRepository` (UUID anti-traversal, view bundle, ZIP) | Optional for Pro outputs. |
| **Domain contracts** | `studio/domain/ports.py`, `value_objects.py`, `errors.py` | `ForegroundSegmenterPort`, `MultiViewSynthesizerPort`, `ShapeGeneratorPort`, `RetopologizerPort`, `ModelRepositoryPort`, `BlenderExporterPort`, `TextureGeneratorPort`. |

**How Pro consumes without dirtying Free:** make the submodule directory importable read-only (e.g., `sys.path.insert(0, str(ROOT / "hunyuan3d-local-studio"))` in `app_pro.py` / package config) and import `studio.*`; if Pro needs a different signature, wrap the adapter inside `pro_studio/infrastructure/`. Never add Pro code, shims, or config files inside `hunyuan3d-local-studio/`.

## 7. The Next Move (Hand-off)

1. **Close out B1:** review and commit the untracked B1 files (`app_pro.py`, `pro_studio/`, `tests/`, `assets/`, `requirements-pro.txt`, `odd/`, updated `CONTEXT.md`) as work-unit commits on `feat/b1-game-ready-pro`; optionally run the real headless Blender bake end-to-end (T7) and a clean `--recurse-submodules` clone check before merging to `main`.
2. **Then Bloque B2 — `game_humanoid`:** modular MPFB2 humanoid assembler (`B_pro_paso_b2_ensamblador_modular_humanoide_mpfb2.md`); `/api/pro/game-humanoid` is already an isolated 501 placeholder.
3. **Do not implement A2/A4 from Pro:** `xatlas` UV unwrap + `Real-ESRGAN` upscaling (A2) and `MICA`/`HRN` face reconstruction (A4) belong to Bloque A in the Free repo; their spec files still have to be created. Same for A3's missing hollowing/cut scope. Decide separately whether `desarrollo` catches up to `main` (`7a69456`).
