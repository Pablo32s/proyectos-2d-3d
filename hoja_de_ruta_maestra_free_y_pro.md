# ROADMAP_MASTER — Plan de Implementación Escalonada (Free → Pro)

Este documento define el orden exacto de ejecución para completar el repositorio **Free** (`hunyuan3d-local-studio`) y luego construir el repositorio privado **Pro** (`studio-3d-pro`, que consume `hunyuan3d-local-studio` como *Git Submodule* en la carpeta `hunyuan3d-local-studio/`).

Cada fase tiene su propio archivo `*_SPEC.md` autocontenido, listo para ser ejecutado por cualquier agente de programación (OpenCode, Antigravity 2.0, etc.).

---

## Reglas Globales Obligatorias para Cualquier Agente IA

1. **Leer `CONTEXT.md` primero** antes de modificar cualquier archivo.
2. **Clean Architecture / Hexagonal:** Separar estrictamente `studio/domain/` (VOs inmutables `frozen=True`, Ports, Errors), `studio/application/` (DTOs, Use Cases) y `studio/infrastructure/` (adaptadores concretos).
3. **Anti-Monolith Guardrail:**
   * Prohibido engordar `setup_blender_projection.py`, `api.py`, `app.js`, `engine_adapter.py` o `cpp/retopo_core.cpp`.
   * Cada nueva herramienta/librería entra como un **módulo adaptador dedicado** (~150–400 líneas máximo).
4. **Límites de Hardware ($0 local-only):**
   * GPU: 12 GB VRAM (RTX 3060) | RAM: 15 GB.
   * Carga **lazy** obligatoria en modelos de IA + teardown estricto (`del`, `gc.collect()`, `torch.cuda.empty_cache()`, `torch.cuda.ipc_collect()`) antes de cargar el siguiente modelo.
   * Modelos con dependencias conflictivas se instalan en un **`venv` separado** y se invocan vía `subprocess`.
5. **TDD y Cero Regresiones:**
   * Mantener siempre en verde `python -m unittest test_app.py` (12/12) y `python -m unittest discover -s tests -v`.
   * Agregar tests unitarios con mocks para cada adaptador nuevo.

---

## Orden de Ejecución Escalonada

### Bloque A — Repositorio Free (`hunyuan3d-local-studio`)
*(Todo lo implementado acá lo hereda automáticamente el repo Pro vía Git Submodule)*

| Paso | Archivo Spec | Qué agrega |
| :--- | :--- | :--- |
| **A1** | `PAINT_UPGRADE_SPEC.md` | Fix de erosión en `FallbackAlbedo` + integración de **Hunyuan3D-Paint**. |
| **A2** | `FREE_01_UV_AND_UPSCALING_SPEC.md` | Unwrap UV en C++ con **`xatlas`** + upscaling opcional 2x/4x con **`Real-ESRGAN`**. |
| **A3** | `FREE_02_PRINT3D_PREP_SPEC.md` | Preparación física para impresión 3D: base plana, ahuecado con drenaje y corte con encastres (`trimesh` / `PyMeshFix` / `manifold3d`). |
| **A4** | `FREE_03_FACE_PRECISION_SPEC.md` | Reconstrucción facial 3D de alta precisión (**`MICA` / `HRN`** en `venv` aislado) + fusión en Blender para miniaturas de personas reales. |

### Bloque B — Repositorio Pro (`studio-3d-pro`, privado)
*(Crear repo privado en la carpeta padre y montar el Free como `git submodule add <url> hunyuan3d-local-studio`)*

| Paso | Archivo Spec | Qué agrega |
| :--- | :--- | :--- |
| **B1** | `GAME_READY_SPEC.md` | Estructura del repo Pro + submódulo `hunyuan3d-local-studio/` + pipeline **`game_creature`** (low-poly + bake Normal/AO + `.glb` universal + prompts Gemini). |
| **B2** | `PRO_01_HUMANOID_MPFB2_SPEC.md` | Ensamblador modular **`game_humanoid`** con **MPFB2** (altura/contextura, ropa separada, `Surface Deform`, `Data Transfer` de huesos, máscaras RGB). |
| **B3** | `PRO_02_AUTORIG_UNIRIG_SPEC.md` | Auto-rigging por IA con **`UniRig`** para criaturas no humanas (`game_creature`) exportadas en `.glb` animable. |