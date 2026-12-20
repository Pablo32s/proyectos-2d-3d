# B1 — studio-3d-pro scaffold + `game_creature` game-ready pipeline

Objective: execute only Bloque B1 (`B_especificaci_n_de_modo_game_ready_y_arquitectura_pro.md`) on the Pro root, consuming the Free submodule strictly read-only.
Branch: `feat/b1-game-ready-pro` (from `main` @ `ad3b3a4`) | Delivery strategy: `ask-on-risk` | Test runner: `~/Hunyuan3D-2/venv/bin/python -m unittest discover -s tests -v`

## Specs

- **S1 (hard rule — repo topology & read-only submodule):** Pro repo root is `/home/pabloponce/proyectos-2d-3d`; private GitHub remote (`origin`) already configured and pushed. **Never modify anything inside `hunyuan3d-local-studio/`.** All new code lives at the Pro root (`app_pro.py`, `pro_studio/`, `tests/`, ...) and consumes Free adapters read-only via `sys.path` or wrappers in `pro_studio/infrastructure/`.
  - User verbatim: "Regla estricta: NO modifiques nada dentro del submódulo hunyuan3d-local-studio/. Todo el código nuevo va en la raíz Pro (app_pro.py, pro_studio/, tests/, etc.), consumiendo los adaptadores de Free en modo solo lectura vía sys.path o wrappers en pro_studio/infrastructure/."
- **S2 (Clean Architecture / immutable VOs / pipeline isolation):** `pro_studio/domain/` (immutable `frozen=True` VOs, Ports, Errors), `pro_studio/application/` (DTOs, Use Cases), `pro_studio/infrastructure/` (concrete adapters), `pro_studio/api/`, `pro_studio/ui/`. Never mix 3D print, `game_creature`, modular humanoid or 2D pixel-art logic.
  - User verbatim: "Respetá Clean Architecture, Value Objects inmutables y aislamiento estricto entre pipelines (no mezclar lógica de impresión 3D, game_creature, humanoide modular ni pixel art 2D)."
- **S3 (folder structure, GAME_READY_SPEC §1):** `assets/base_meshes/`, `assets/wardrobe/`, `pro_studio/api/pro_routes.py` (`/api/pro/generate-prompt`, `/api/pro/game-creature`, `/api/pro/game-humanoid`), `pro_studio/domain/game_presets.py` (triangle/scale/export presets: Universal GLB, Godot, Unity, Unreal), `pro_studio/domain/prompt_templates.py` (2x2 turnaround templates per entity type), `pro_studio/infrastructure/gemini_client.py`, `pro_studio/infrastructure/blender_game_creature.py` (Headless Blender 5.2: PBR High-to-Low Normal/AO bake + `.glb`/`.fbx` export), `pro_studio/infrastructure/blender_game_humanoid.py` (B2 reserved), `pro_studio/ui/pro_index.html` (4 isolated modes), `app_pro.py` (FastAPI entrypoint mounting Free submodule + `pro_studio`), `README.md`.
- **S4 (4 isolated modes, GAME_READY_SPEC §2):** `csg` (Free submodule, manifold `.stl`), `organic_print` (Free submodule, `.stl`/`.obj` + `.blend`), `game_creature` (Pro, low-poly `.glb` + PBR Albedo/Normal/AO), `game_humanoid` (Pro, rigged `.glb` + RGB masks — reserved for B2, not implemented in B1). Modes with incompatible options never share a single form; the UI separates them into isolated tabs.
- **S5 (export standard `target_engine`, GAME_READY_SPEC §3):** single `.glb` (glTF 2.0) export pipeline: `universal_glb` (default), `godot` (identical to universal), `unity` (optional `.fbx` with `path_mode='COPY'` + embedded textures), `unreal` (optional `.fbx`; UE5 auto-scales m→cm and flips the Normal Map green channel on glTF import). Y-up, meters, Normal OpenGL (`+Y`), pivot at feet `(0, 0, 0)`.
- **S6 (`game_creature` pipeline, GAME_READY_SPEC §4):**
  1. High-poly from Hunyuan3D-2 (`HighPolyMesh`).
  2. Low-poly `quad_cpp`: `criatura`/`animal`: `target_faces = 5000..6000` quads (≈ 10.000–12.000 triangles); `prop`/`objeto`: `target_faces = 1500..2000` quads (≈ 3.000–4.000 triangles); export with `crease_angle_deg = 180.0`.
  3. Albedo projection: 4 orthographic cameras + `VisMask` (`BVHTree`) + `EMIT` bake + UV inpainting + edge cleanup + `chroma_boost` (or `Hunyuan3D-Paint` when active).
  4. Bake PBR High-to-Low (Cycles CPU): Normal Map `2048x2048` Non-Color, `type='NORMAL'`, `use_selected_to_active=True` (`HighPolyMesh` → `LowPolyMesh`), `cage_extrusion = 0.02`, `max_ray_distance = 0.05`; Ambient Occlusion `2048x2048` Non-Color, `type='AO'`, `samples = 16`; final PBR material connecting `Albedo`, `Normal Map` and `Roughness` base (`0.55` estilizado / `0.45` plástico-cuero).
  5. Export: pivot `(0, 0, 0)`, applied scale `(1, 1, 1)`, `bpy.ops.export_scene.gltf(export_format='GLB', export_yup=True, export_apply=True)`.
  - Verification criteria: `.glb` ≤ 12.000 triangles for creatures (≤ 4.000 for props) with Albedo + Normal Map packed, pivot `(0, 0, 0)`; clean submodule clone with `--recurse-submodules` lifts `app_pro.py` without import errors.
- **S7 (Gemini prompt generator with variables, GAME_READY_SPEC §4):** backend injects the pose by `entity_type`:
  - `criatura`: `"neutral symmetrical standing pose with limbs, tail, and accessories clearly separated from the torso"`
  - `animal`: `"neutral standing quadruped pose with all four legs clearly separated and visible from every angle"`
  - `prop`: `"centered symmetrical neutral orientation, floating cleanly with no ground contact shadows"`
  - Template verbatim:
    ```text
    Create a clean 2x2 orthographic turnaround sheet for 3D game asset generation (front view top-left, back view top-right, left profile bottom-left, right profile bottom-right) of a {entity_type}: {description}.

    Strict requirements:
    - Pose: {pose_from_entity_type}.
    - Style: {style} (clean geometry, readable silhouettes, game-ready proportions).
    - Lighting: completely flat, even, diffused studio lighting with NO harsh shadows, NO rim lighting, and NO ambient occlusion baked onto the surface.
    - Background: solid uniform mid-gray (#808080) with zero floor shadows or gradients.
    - Camera: true orthographic projection (zero perspective distortion), eye-level elevation, identical vertical height and horizontal alignment across all four views.
    - Consistency: exact same proportions, colors, and details across all 4 angles. No text, no watermarks, no grid lines.
    ```
  - Assumption (kept local-first): Gemini is optional (`GEMINI_API_KEY`); without it the prompt endpoint still returns the deterministic template prompt ($0 local-only rule), and only image generation / enhancement return an explicit unavailable error.
- **S8 (tests):** run Pro unit + integration tests without writing inside `hunyuan3d-local-studio/`.
- **S9 (CONTEXT.md):** mark the private remote as configured/pushed and the real B1 state.
- **S10 (stop point):** show the exact local command to lift `app_pro.py`; stop at B1 (no B2, no Pixel Art yet).

## Tasks

- [ ] T1 (S1,S3) — branch + assets dirs + `README.md` + `requirements-pro.txt` + `pro_studio/infrastructure/free_bridge.py` + package bootstrap — route: inline
- [ ] T2 (S2,S5,S7) — domain: errors, `game_presets.py`, `game_creature.py`, `prompt_templates.py`, ports + unit tests — route: inline
- [ ] T3 (S2,S6) — application: DTOs + `generate_prompt.py` + `generate_game_creature.py` + unit tests — route: inline
- [ ] T4 (S1,S6) — infrastructure: Free adapters, asset repository, Gemini client, Blender runner/albedo/bake adapters + unit tests — route: inline
- [ ] T5 (S6,S5) — `blender_game_creature.py` bpy script + `blender_game_humanoid.py` B2 stub — route: inline
- [ ] T6 (S3,S4) — API schemas + `pro_routes.py` + app factory + `app_pro.py` + `pro_index.html` + sprite + tests — route: inline
- [ ] T7 (S8) — full Pro unit + integration run (incl. real headless Blender bake); verify submodule clean — route: inline
- [ ] T8 (S9,S10) — update `CONTEXT.md`; final report — route: inline

## Log

### L1 — user request (verbatim, 2026-12-20)

Leé CONTEXT.md, hoja_de_ruta_maestra_free_y_pro.md y PRO_VISION_GAME_ASSETS.md, y ejecutá únicamente B_especificaci_n_de_modo_game_ready_y_arquitectura_pro.md (Paso B1).

Aclaraciones sobre CONTEXT.md:
- El remote privado en GitHub (origin/main) ya está configurado y pusheado.
- Regla estricta: NO modifiques nada dentro del submódulo hunyuan3d-local-studio/. Todo el código nuevo va en la raíz Pro (app_pro.py, pro_studio/, tests/, etc.), consumiendo los adaptadores de Free en modo solo lectura vía sys.path o wrappers en pro_studio/infrastructure/.
- Respetá Clean Architecture, Value Objects inmutables y aislamiento estricto entre pipelines (no mezclar lógica de impresión 3D, game_creature, humanoide modular ni pixel art 2D).

Al terminar:
1. Corré los tests unitarios e integración de la capa Pro (sin escribir dentro de hunyuan3d-local-studio/).
2. Actualizá CONTEXT.md marcando el remote privado configurado y el estado real de B1.
3. Mostrame el comando exacto para levantar app_pro.py en local y frená ahí (no avances a B2 ni a Pixel Art todavía).

### Decisions & evidence

- Free runtime venv is `~/Hunyuan3D-2/venv/bin/python` (has fastapi, trimesh, pymeshlab, manifold3d, httpx; torch 2.6.0+cu124). Pro tests run with that interpreter; no new third-party dependency added (Gemini REST over stdlib `urllib`).
- B1 scope = GAME_READY_SPEC §6 Fase 1 (repo scaffold + `app_pro.py`) + Fase 2 (`game_creature`). Fase 3 (`game_humanoid`) belongs to B2 per roadmap and stays a disabled/501 placeholder (spec S4/S10).
- Free's UI uses absolute URLs (`/health`, `/api/*`, `/static/*`). `app_pro.py` builds Pro on top of Free's `create_app()` (same origin), replaces `/` with the Pro shell and serves Free UI at `/free`; Free outputs/logs are redirected to Pro-owned `outputs/free/` so nothing is ever written inside the submodule.
- Write outputs under `outputs/pro/` (gitignored). `assets/base_meshes/` and `assets/wardrobe/` are created with `.gitkeep` (content arrives in B2).
