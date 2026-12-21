# B2 Fase 1 — Humanoide Modular (MPFB2)

Objective: implementar B2 Fase 1 en `pro_studio/` sobre Blender 5.2.3 LTS (`bl_ext.blender_org.mpfb`) con cuerpo paramétrico, rig estándar integrado de MPFB2, normalización física (`Z = 0`, altura objetivo en metros) y exportación `humanoid.glb` (+ `humanoid.fbx` opcional).

Branch: `feat/pro-humanoid-mpfb2` | Submódulo `hunyuan3d-local-studio/`: estrictamente solo lectura | Test runner: `~/Hunyuan3D-2/venv/bin/python -m unittest discover -s tests`

## Scope

### Fase 1 (implementada en esta rama)
- **Dominio (`pro_studio/domain/humanoid.py`, `pro_studio/domain/humanoid_ports.py`):**
  - `HumanoidMorphology` (`frozen=True`): `gender`, `age`, `muscle`, `weight`, `proportions` en `[0.0, 1.0]` y `height_m` en `[1.2, 2.2]`.
  - `HumanoidRigType`: rigs builtin reales de `bl_ext.blender_org.mpfb` (`cmu_mb`, `default`, `default_no_toes`, `game_engine`, `game_engine_with_breast`, `mixamo`, `mixamo_unity`, `openpose`) más `none`.
  - `HumanoidTargetEngine`: `universal_glb`, `godot`, `unity`.
  - `HumanoidSpec` (`frozen=True`): morfología + `rig_type` + `target_engine` + `export_fbx: bool`.
  - `HumanoidMetrics` (`frozen=True`): `verts`, `tris`, `bones`, `height_m`, `rig_type`, `files`.
  - Ports: `HumanoidGeneratorPort`, `HumanoidRepositoryPort`.
- **Infraestructura:**
  - `pro_studio/infrastructure/blender/mpfb2_humanoid_worker.py`: script headless que corre dentro de Blender 5.2.3 LTS (sin `--factory-startup`), verifica `addon_utils.check("bl_ext.blender_org.mpfb")` antes de llamar `enable`, genera el humanoide con `HumanService.create_human`, normaliza pies del cuerpo visible en `Z = 0` y altura exacta `height_m`, aplica `HumanService.add_builtin_rig` si `rig_type != "none"`, limpia la geometría helper (aplicando el modificador MASK `Hide helpers`), exporta `humanoid.glb` (y `humanoid.fbx` si se pidió) y escribe JSON de métricas (`verts`, `tris`, `bones`, `height_m`, `rig_type`, `files`).
  - `pro_studio/infrastructure/mpfb2_blender_adapter.py`: `Mpfb2BlenderAdapter` con subproceso aislado, `--python-exit-code 1`, timeout configurable, detección de disponibilidad de Blender/MPFB2 y mapeo de errores limpios (`ProEngineUnavailableError`, `ProBlenderError`).
  - `pro_studio/infrastructure/humanoid_repository.py`: persistencia UUID-safe en `outputs/pro/humanoids/<uuid>/` con guardas anti-traversal.
- **Aplicación y API:**
  - `pro_studio/application/humanoid_dtos.py`, `pro_studio/application/use_cases/generate_humanoid.py`.
  - `pro_studio/api/humanoid_schemas.py`, `pro_studio/api/humanoid_routes.py` montado en `pro_studio/api/app_factory.py`:
    - `GET /api/pro/humanoid/options`
    - `POST /api/pro/humanoid/generate`
  - El placeholder `POST /api/pro/game-humanoid` (HTTP 501) se mantiene intacto para preservar compatibilidad con el contrato/tests existentes de B1.
- **UI:**
  - Pestaña `Humanoid` en `pro_studio/ui/pro_index.html` y controlador Vanilla JS IIFE `pro_studio/ui/humanoid.js` (sliders de morfología, selector de rig y motor, checkbox de FBX, estado/errores, métricas y descargas `.glb`/`.fbx` sin librerías externas).

### Fase 2 (futuro — fuera de alcance en Fase 1)
- Packs modulares de ropa (`Surface Deform` + `Data Transfer` de pesos), pelo, calzado y accesorios por sockets.
- Máscaras Color ID (RGB) por equipo y horneado opcional en albedo (`bake_team_colors`).
- Preset de uniformes desde `assets/wardrobe/`.
