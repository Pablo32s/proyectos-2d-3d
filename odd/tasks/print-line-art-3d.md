# SPEC: `line_print` (Logo & Photo -> Printable 3D Outlines)

## 1. Scope & Hard Rules
- **Goal:** Standalone `Line-to-3D` tab in `pro_studio/` converting logos (SVG/PNG/JPG) or photos (e.g. pet face) into watertight `.stl` (`1 unit = 1 mm`) with exact edge-to-edge target size $X$ (`outer` | `inner` | `center`) + fixed wall thickness $W$ (no wall distortion on resize) + mount styles (`cutout` | `stand` | `plaque`).
- **Isolation:** `hunyuan3d-local-studio/` is READ-ONLY. Zero coupling to `game_creature`, `game_humanoid`, or `pixel_art` (only DI reuse of `BackgroundRemoverPort`).
- **AST Guard:** Zero imports of `torch`, `bpy`, `hy3dgen`, `trimesh`, `shapely`, `manifold3d`, `cv2`, `onnxruntime` in `domain/`, `application/`, `api/`, or unit tests.
- **Runtime:** 100% CPU-first / $0 local. Optional ONNX line-art model must be lazy-loaded with explicit teardown + fallback warning.
- **UI:** Pure Vanilla JS IIFE (`pro_studio/ui/line_print.js`).
- **Tests:** Keep full suite green: `~/Hunyuan3D-2/venv/bin/python -B -m unittest discover -s tests -t .`

---

## 2. Token-Saving Workflow (1 Phase = 1 Chat)
Per chat: attach ONLY this file + files listed under **Read only**, run only that phase, verify tests, commit on `desarrollo`.

---

## Phase 1 — Domain VOs & Ports (0 External Deps)
- **Read only:** `pro_studio/domain/pixel_art_ports.py`
- **Create:**
  - `pro_studio/domain/line_print.py` (`@dataclass(frozen=True)` + Enums):
    - `LinePrintSourceMode`: `logo_solid` | `logo_outline` | `photo_lineart`
    - `MeasureMode`: `outer` | `inner` | `center`
    - `MeasureAxis`: `width` | `height` | `max_dim`
    - `MountStyle`: `cutout` | `stand` | `plaque`
    - `LineArtDetail`: `low` | `medium` | `high`
    - `LinePrintSpec`: `source_mode`, `target_size_mm` ($10..400$), `measure_axis`, `measure_mode`, `wall_thickness_mm` ($0.8..20$), `height_mm` ($0.8..100$), `clearance_mm` ($-2..5$), `mount_style`, `base_thickness_mm` ($0.6..10$), `simplify_tolerance` ($0..5$), `remove_bg: bool = True`, `lineart_detail: LineArtDetail = medium`. Emit nozzle warning if `wall_thickness_mm < 1.2`.
    - `LinePrintPreviewResult`: `svg_content: str`, `outer_width_mm: float`, `outer_height_mm: float`, `inner_span_mm: float`, `island_count: int`, `has_floating_islands: bool`, `warnings: tuple[str, ...]`.
    - `LinePrintArtifacts`: `asset_id: str`, `stl_path: str`, `svg_path: str`, `metrics: LinePrintPreviewResult`, `is_watertight: bool`, `triangle_count: int`.
  - `pro_studio/domain/line_print_ports.py`:
    - `LineExtractorPort` (image/SVG bytes -> normalized 2D polylines/polygons)
    - `ParametricExtruderPort` (2D geometry + `LinePrintSpec` -> `LinePrintPreviewResult` / `.stl` export)
    - `LinePrintRepositoryPort` (UUID-safe persistence under `outputs/pro/line-print/`)
  - `tests/test_line_print_domain.py`: VO range validation, nozzle warning, AST isolation check.
- **Verify:** `~/Hunyuan3D-2/venv/bin/python -B -m unittest tests/test_line_print_domain.py`

---

## Phase 2 — 2D->3D Parametric Geometry Engine
- **Read only:** `pro_studio/domain/line_print.py`, `pro_studio/domain/line_print_ports.py`
- **Create:**
  - `pro_studio/infrastructure/line_print/__init__.py`
  - `pro_studio/infrastructure/line_print/svg_contour_loader.py`: SVG curve parser + binary logo (PNG/JPG) contour extractor.
  - `pro_studio/infrastructure/line_print/parametric_extruder.py`:
    - Exact 2D `shapely` scaling to `target_size_mm` ($X$) + `clearance_mm`, then offset by `wall_thickness_mm` ($W$): inward (`outer`), outward (`inner`), $\pm W/2$ (`center`).
    - Connected-component check (`island_count`); preview SVG tags detached islands with `class="island-warning"`.
    - Manifold `.stl` extrusion (`trimesh`/`manifold3d`, `1 unit = 1 mm`); boolean-unions `stand` pedestal or `plaque` backing. Reports real bbox in mm + `is_watertight`.
  - `tests/test_line_print_geometry.py`: CPU-only synthetic shapes; assert `outer`/`inner` match $X$ within $< 0.05\text{ mm}$, 2-island detection, watertight `.stl`.
- **Verify:** `~/Hunyuan3D-2/venv/bin/python -B -m unittest tests/test_line_print_geometry.py`

---

## Phase 3 — Photo Line-Art Extractor (Pets / Portraits)
- **Read only:** `pro_studio/domain/line_print_ports.py`, `pro_studio/infrastructure/pixel_art/bg_remover_adapter.py`
- **Create:**
  - `pro_studio/infrastructure/line_print/photo_lineart_extractor.py`:
    - Optional BG removal via injected `BackgroundRemoverPort`.
    - Deterministic CPU backend: bilateral smoothing + XDoG tuned by `lineart_detail`.
    - Clean hook for optional lazy ONNX line-art backend (explicit fallback `warning` if weights absent).
    - Morphological speckle cleanup, skeletonization, simplified 2D polylines.
  - `tests/test_line_print_extractor.py`: CPU-only synthetic images + mocked `BackgroundRemoverPort`, zero model downloads.
- **Verify:** `~/Hunyuan3D-2/venv/bin/python -B -m unittest tests/test_line_print_extractor.py`

---

## Phase 4 — Application, Repository & FastAPI Routes
- **Read only:** `pro_studio/domain/line_print.py`, `pro_studio/domain/line_print_ports.py`, `pro_studio/api/app_factory.py`, `pro_studio/api/remove_bg_routes.py`
- **Create / Edit:**
  - `pro_studio/infrastructure/line_print/line_print_repository.py`: UUID-safe storage in `outputs/pro/line-print/<uuid>/`, strict path-traversal guards.
  - `pro_studio/application/line_print_dtos.py`
  - `pro_studio/application/use_cases/preview_line_print.py`
  - `pro_studio/application/use_cases/export_line_print.py`
  - `pro_studio/api/line_print_routes.py`:
    - `GET /api/pro/line-print/options`
    - `POST /api/pro/line-print/preview` (multipart file + params -> inline SVG, mm dims, `island_count`, `warnings`)
    - `POST /api/pro/line-print/export` (multipart file + params -> `asset_id`, `stl_url`, `svg_url`, metrics, `is_watertight`)
  - Mount router in `pro_studio/api/app_factory.py`.
  - `tests/test_line_print_api.py`: `TestClient` 200/400/422/500, path-traversal, `create_pro_app` mount.
- **Verify:** `~/Hunyuan3D-2/venv/bin/python -B -m unittest tests/test_line_print_api.py`

---

## Phase 5 — Vanilla JS UI (2-Step Flow) & `CONTEXT.md`
- **Read only:** `pro_studio/ui/pro_index.html`, `pro_studio/ui/remove_bg.js`, `pro_studio/api/line_print_routes.py`, `CONTEXT.md`
- **Create / Edit:**
  - `pro_studio/ui/line_print.js` (pure Vanilla JS IIFE):
    - **Step 1 (2D Preview):** source mode, target $X$ (mm), measure mode (`outer`/`inner`/`center`), wall $W$ (mm), detail level; renders SVG with mm dimensions and highlights floating islands in red.
    - **Step 2 (3D Export):** mount style (`cutout`/`stand`/`plaque`), height $H$ (mm), base thickness, `.stl` & `.svg` download links.
  - Add `Line-to-3D` tab to `pro_studio/ui/pro_index.html`.
  - Update `CONTEXT.md` with module summary and final test count.
- **Verify:**
  - `node --check pro_studio/ui/line_print.js`
  - `~/Hunyuan3D-2/venv/bin/python -B -m unittest discover -s tests -t .`