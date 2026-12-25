# B3 — Print-Ready Figurine Pipeline (Photo → 2D Prompt → 3D SLA/FDM)

## Objective
Add an independent **Print Figurine** tab to `proyectos-2d-3d` that turns reference photos into watertight, 3D-printable figurines optimized for **Resin (SLA)** and **Filament (FDM)**.

To maximize facial/silhouette fidelity without overloading the local 12 GB VRAM GPU, the workflow starts with a **mandatory 2D Reference Prompt Generator** (used externally to create a clean orthographic turnaround or front view), followed by local 3D processing in Blender 5.2.3 LTS headless.

## Architectural Constraints
- **Clean Architecture (`pro_studio/`):** Strict separation across `domain/`, `application/`, `infrastructure/`, `api/`, and `ui/`.
- **Strict Isolation:** Never read or modify `hunyuan3d-local-studio/`. Zero imports of `bpy`, `torch`, `hy3dgen`, or `trimesh` in `domain/`, `application/`, `api/`, host adapters, repositories, or unit tests (enforced by AST tests).
- **UI:** Pure Vanilla JS inside an IIFE (`pro_studio/ui/figurine.js`), no external JS frameworks.
- **Blender Execution:** Headless subprocess (`blender --background --factory-startup --python-exit-code 1`) using built-in `bpy` / `bmesh` operators (no external add-ons required).
- **Verification:** 100% CPU-only `unittest` suite using fakes/mocks, plus one isolated Blender smoke test in `/tmp` cleaned up afterward.

---

## Phase 1 (MVP) — Mandatory 2D Prompt Builder + Blender Print-Ready Processor

### 1.1 Mandatory 2D Prompt Builder (Deterministic Domain Service)
Generates a copy-ready English image-generation prompt tailored for 3D reconstruction and printing.
- **Inputs (validated Value Objects):**
  - `view_mode`: `turnaround_2x2` (default) | `single_front`
  - `style`: `resin_1_7` (1:7 semi-realistic collectible resin figurine) | `animated_3d` (semi-realistic 3D animated film style)
  - `subject_scope`: `single_subject` | `isolate_left` | `isolate_right` | `merged_group` (e.g., person + pet fused as one solid printable volume)
  - `pose_mode`: `compact_print_friendly` (arms/hands close to torso/pockets, no fragile overhangs) | `keep_reference_pose`
  - `complete_cropped_lower`: `bool` (default `true` — naturally complete cropped legs/footwear)
  - `extra_notes`: optional short string (sanitized, max 240 chars)
- **Non-negotiable rules baked into generated prompt:**
  - True-to-life proportions (not chibi), faithful facial and hair likeness, sculpted hair volumes (no loose thin strands).
  - Compact, solid, print-friendly geometry with grounded footwear.
  - Flat `#808080` mid-gray background, even neutral studio lighting (no cast shadows, no props, no text, no borders).
  - For `turnaround_2x2`: unbordered, unlabeled 2x2 orthographic grid (front, strict 90° left profile, strict 90° right profile, back), ~85% quadrant fill, locked horizontal alignments across head, shoulders, waist, knees, and feet.

### 1.2 Blender 5.2.3 Headless Print-Ready Worker
Processes an uploaded `.glb` / `.obj` mesh (from B1 / Hunyuan3D-2 or external tools) into a slicer-ready figurine.
- **Inputs (validated Value Objects):**
  - `printer_profile`: `sla_resin` | `fdm_filament`
  - `target_height_mm`: float (`50.0` to `300.0`; defaults: `120.0` for SLA, `160.0` for FDM)
  - `relief_strength`: float (`0.0` to `1.0`) — converts embedded texture luminance/normal detail into subtle physical displacement before remesh (optional if texture exists)
  - `add_base`: `bool` (default `true`)
  - `base_mode`: `merged` | `separate`
  - `base_diameter_mm`: optional float (auto-calculated from footprint + margin if omitted)
  - `base_thickness_mm`: float (defaults: `3.5` SLA, `5.0` FDM with subtle bottom chamfer)
  - `export_3mf`: `bool` (default `false`; `.stl` always exported, plus preview `.glb`)
- **Profile Defaults:**
  - **`sla_resin`:** fine Voxel Remesh (`0.18 mm`–`0.25 mm`), crisp subtle texture relief, minimal smoothing, thin circular base (`3.5 mm`).
  - **`fdm_filament`:** medium Voxel Remesh (`0.35 mm`–`0.45 mm`), slightly stronger relief followed by gentle `SMOOTH` pass for 0.4 mm nozzle readability, reinforced base (`5.0 mm`).
- **Geometry Pipeline (Blender Worker):**
  1. Import `.glb`/`.obj`, join meshes, apply transforms, align feet flat on `Z = 0`, center X/Y, scale uniformly to `target_height_mm` (working in millimeters / consistent Blender unit scale).
  2. Optional texture-to-displacement relief pass (high-res subdivision + Displace from image texture luminance if present, safe no-op if untextured).
  3. Watertight consolidation via `REMESH` (`VOXEL`), recalculate normals outward, optional gentle smooth (FDM), and clean `DECIMATE` cap if polygon count exceeds safe slicer ceiling.
  4. Optional circular base at `Z = 0` (exact boolean union if `merged`, or exported as `base.stl` if `separate`).
  5. `bmesh` validation metrics: `is_manifold`, `non_manifold_edges`, `verts`, `tris`, `dimensions_mm` (`x`, `y`, `z`), `volume_cm3`, `files`.
  6. Export `figurine.stl` (+ `base.stl` if separate, + `figurine.glb` for inspection).

### 1.3 API & Storage Contract
- **Repository:** UUID-safe directory `outputs/pro/figurines/<uuid>/` with path-traversal guards.
- **Endpoints (mounted in `pro_studio/api/app_factory.py`):**
  - `GET /api/pro/figurine/options` — profiles, defaults, constraints, and prompt builder choices.
  - `POST /api/pro/figurine/prompt` — returns deterministic 2D prompt text + checklist.
  - `POST /api/pro/figurine/prepare` — multipart upload (`.glb`/`.obj`) + form params → returns job ID, metrics (`dimensions_mm`, `volume_cm3`, `is_manifold`, `tris`), warnings, and download URLs.

### 1.4 UI (`Print Figurine` Tab)
- **Step 1 Gate (Mandatory UX flow):** Prompt Builder card at top with form selectors, generated English prompt box, **Copy Prompt** button, and explicit checklist acknowledgment ("I generated the clean 2D reference / 3D base mesh") that highlights/unlocks Step 2.
- **Step 2 Card:** Upload `.glb`/`.obj`, select **Resin (SLA)** vs **Filament (FDM)**, adjust height (mm), relief strength, and circular base options, run processing, display manifold/size/volume badges, and download `.stl` (and `base.stl` / `.glb`).

---

## Phase 2 (Planned Next) — End-to-End 2D Sheet Ingestion → 3D → STL
- Upload the generated 2D image directly in the same tab.
- Automatic **2x2 orthographic quadrant splitter** (Pillow) + background removal reusing the existing `rembg` adapter (`birefnet-general` / `isnet-general-use`).
- Bridge the cleaned view(s) to the existing 3D generator backend, then feed the resulting `.glb` automatically into the Phase 1 Blender Print-Ready Worker.