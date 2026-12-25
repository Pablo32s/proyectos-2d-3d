# SPEC: `svg_gen` (Standalone Raster -> Web-Ready SVG Generator)

## 1. Scope & Hard Rules
- **Goal:** Standalone `SVG Gen` tab in `pro_studio/` (same philosophy as `Remove BG`) converting PNG/JPG/WebP into clean, web-ready `.svg` icons and flat vectors (`mono_icon` | `multicolor` | `outline`), with `viewBox` normalization, `currentColor` or CSS variables (`var(--icon-cN, #HEX)`), auto-detected or manual $N$-color palette (`2..12`), live UI color swatches, and one-click Copy `<svg>` / Download `.svg`.
- **Non-goals:** No photo-to-SVG or gradient mesh tracing (flat colors only).
- **Isolation:** `hunyuan3d-local-studio/` is READ-ONLY. Zero coupling to `game_creature`, `game_humanoid`, `pixel_art`, or `line_print` (only DI reuse of `BackgroundRemoverPort`).
- **AST Guard:** Zero imports of `torch`, `bpy`, `hy3dgen`, `trimesh`, `shapely`, `manifold3d`, `cv2`, `onnxruntime` in `domain/`, `application/`, `api/`, or unit tests.
- **Runtime:** 100% CPU-only, $0 local, zero GPU VRAM.
- **UI:** Pure Vanilla JS IIFE (`pro_studio/ui/svg_gen.js`).
- **Tests:** Keep full suite green: `~/Hunyuan3D-2/venv/bin/python -B -m unittest discover -s tests -t .`

---

## 2. Token-Saving Workflow (1 Phase = 1 Chat)
Per chat: attach ONLY this file + files listed under **Read only**, run only that phase, verify tests, commit on `desarrollo`.

---

## Phase 1 — Domain VOs & Ports (0 External Deps)
- **Read only:** `pro_studio/domain/pixel_art_ports.py`
- **Create:**
  - `pro_studio/domain/svg_gen.py` (`@dataclass(frozen=True)` + Enums):
    - `SvgMode`: `mono_icon` | `multicolor` | `outline`
    - `SvgViewBoxPreset`: `original` | `icon_24` | `icon_32` | `icon_64`
    - `SvgGenConfig`:
      - `mode: SvgMode = SvgMode.MONO_ICON`
      - `remove_bg: bool = True`
      - `threshold: int = 128` ($1..254$, for `mono_icon`/`outline`)
      - `invert: bool = False`
      - `color_count: int | None = None` (`None` = auto-detect `2..12`, or explicit int $2..12$ for `multicolor`)
      - `use_css_vars: bool = False` (for `multicolor`: emits `fill="var(--icon-c1, #RRGGBB)"`)
      - `simplify_tolerance: float = 1.0` ($0.0..10.0$)
      - `min_area_px: int = 16` ($1..10000$, speckle filter)
      - `stroke_width: float = 2.0` ($0.5..12.0$, for `outline`)
      - `viewbox_preset: SvgViewBoxPreset = SvgViewBoxPreset.ICON_24`
      - `use_current_color: bool = True` (for `mono_icon` and `outline`)
      - `precision: int = 2` ($0..4$, decimal rounding in path `d` attribute)
    - `SvgGenResult`: `asset_id: str`, `filename: str`, `svg_content: str`, `svg_url: str`, `viewbox: str`, `path_count: int`, `byte_size: int`, `mode: SvgMode`, `detected_colors: tuple[str, ...] = ()`, `backend_used: str = ""`, `warning: str | None = None`.
  - `pro_studio/domain/svg_gen_ports.py`:
    - `SvgVectorizerPort`: `vectorize(image_bytes: bytes, config: SvgGenConfig) -> SvgGenResult` (or raw SVG + metrics VO).
    - `SvgGenRepositoryPort`: UUID-safe persistence under `outputs/pro/svg-gen/<uuid>/<stem>.svg`.
  - `tests/test_svg_gen_domain.py`: VO range validation (`color_count` `None` vs `2..12`), defaults, AST isolation check.
- **Verify:** `~/Hunyuan3D-2/venv/bin/python -B -m unittest tests/test_svg_gen_domain.py`

---

## Phase 2 — CPU Vectorizer & SVG Optimizer Engine
- **Read only:** `pro_studio/domain/svg_gen.py`, `pro_studio/domain/svg_gen_ports.py`
- **Create:**
  - `pro_studio/infrastructure/svg_gen/__init__.py`
  - `pro_studio/infrastructure/svg_gen/raster_to_svg.py`:
    - Optional BG removal via injected `BackgroundRemoverPort` (lazy, CPU-only).
    - `mono_icon`: alpha/luminance mask -> polygon contours (`shapely`/NumPy) -> simplified `<path>` with `fill-rule="evenodd"` (preserves holes cleanly).
    - `multicolor`:
      - Pre-clean anti-aliasing artifacts on visible pixels (3x3 median filter).
      - If `color_count is None`: auto-detect dominant flat colors (merge RGB clusters within Euclidean distance $< 25$, drop colors covering $< 0.5\%$ of foreground area, clamp to `2..12`).
      - Quantize visible pixels to $N$ colors (Pillow/NumPy), vectorize each color layer sorted largest-to-smallest area (optional micro-buffer `0.25px` on lower layers to prevent hairline gaps).
      - Emit grouped layers `<g data-color-id="0" fill="#RRGGBB">` (or `fill="var(--icon-c1, #RRGGBB)"` when `use_css_vars=True`) and return `detected_colors` tuple (`#RRGGBB`).
    - `outline`: contour/edge extraction -> `<path fill="none" stroke="..." stroke-linecap="round" stroke-linejoin="round" stroke-width="...">`.
  - `pro_studio/infrastructure/svg_gen/svg_optimizer.py`:
    - Scales & centers geometry into `viewBox` (`0 0 24 24`, `0 0 32 32`, `0 0 64 64`, or original dims) preserving aspect ratio.
    - Applies `currentColor` when enabled (`mono_icon`/`outline`), rounds coordinates to `config.precision`, strips redundant whitespace, returns valid XML `<svg xmlns="http://www.w3.org/2000/svg" viewBox="...">` + `path_count` + `byte_size`.
  - `tests/test_svg_gen_engine.py`: CPU-only synthetic PNGs (square with hole, 3-color flat logo, simple icon); assert valid XML via `xml.etree.ElementTree`, exact `viewBox`, `currentColor` presence, `multicolor` auto-detection (`len(detected_colors) == 3`), `data-color-id` groups, `use_css_vars=True` output, `path_count > 0`, and zero model downloads.
- **Verify:** `~/Hunyuan3D-2/venv/bin/python -B -m unittest tests/test_svg_gen_engine.py`

---

## Phase 3 — Repository, Use Case & FastAPI Routes
- **Read only:** `pro_studio/domain/svg_gen.py`, `pro_studio/domain/svg_gen_ports.py`, `pro_studio/api/app_factory.py`, `pro_studio/api/remove_bg_routes.py`
- **Create / Edit:**
  - `pro_studio/infrastructure/svg_gen/svg_gen_repository.py`: UUID-safe storage in `outputs/pro/svg-gen/<uuid>/<stem>.svg` + strict filename sanitization & path-traversal guards.
  - `pro_studio/application/svg_gen_dtos.py`
  - `pro_studio/application/use_cases/generate_svg.py` (`GenerateSvgUseCase`)
  - `pro_studio/api/svg_gen_routes.py`:
    - `GET /api/pro/svg-gen/options` (modes, viewBox presets, defaults, preview backdrops)
    - `POST /api/pro/svg-gen/generate` (multipart `image` + form params including `color_count: str = "auto"` and `use_css_vars: bool = False` -> `{asset_id, filename, svg_url, svg_content, viewbox, path_count, byte_size, mode, detected_colors, backend_used, warning}` with 400/422/500 mapping)
  - Mount router in `pro_studio/api/app_factory.py` (reusing shared `BackgroundRemoverPort` instance).
  - `tests/test_svg_gen_api.py`: `TestClient` 200/400/422/500 (including `color_count="auto"` and explicit `"4"`), path-traversal, `create_pro_app` mount.
- **Verify:** `~/Hunyuan3D-2/venv/bin/python -B -m unittest tests/test_svg_gen_api.py`

---

## Phase 4 — Vanilla JS UI & `CONTEXT.md`
- **Read only:** `pro_studio/ui/pro_index.html`, `pro_studio/ui/remove_bg.js`, `pro_studio/api/svg_gen_routes.py`, `CONTEXT.md`
- **Create / Edit:**
  - `pro_studio/ui/svg_gen.js` (pure Vanilla JS IIFE):
    - Upload PNG/JPG/WebP, mode selector (`Mono Icon`, `Multicolor`, `Outline`), `viewBox` preset (`24x24`, `32x32`, `64x64`, `Original`), `Remove BG` toggle, simplification slider.
    - Conditional controls: `currentColor` toggle (`mono_icon`/`outline`), `stroke_width` (`outline`), `Colors: Auto / 2..12` + `CSS Variables` toggle (`multicolor`).
    - Live SVG preview with backdrop switcher (`checker`/`light`/`dark`):
      - In `mono_icon`/`outline`: live CSS color picker to test `currentColor`.
      - In `multicolor`: dynamic color swatches for each `detected_colors[i]` that update `[data-color-id="i"]` directly in the DOM (zero backend round-trip) and reflect in **Copy `<svg>`** and **Download `.svg`** (via Blob URL).
    - Stats badge (`viewBox`, `path_count`, `detected_colors.length`, `KB`), **Copy `<svg>`** button, and **Download `.svg`** button.
  - Add `SVG Gen` tab to `pro_studio/ui/pro_index.html`.
  - Update `CONTEXT.md` with `svg_gen` module summary and final test count.
- **Verify:**
  - `node --check pro_studio/ui/svg_gen.js`
  - `~/Hunyuan3D-2/venv/bin/python -B -m unittest discover -s tests -t .`