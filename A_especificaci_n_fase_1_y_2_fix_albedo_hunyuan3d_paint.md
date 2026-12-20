# PAINT_UPGRADE_SPEC — Fase 1 (Fix FallbackAlbedo) + Fase 2 (Hunyuan3D-Paint)

Objetivo: eliminar manchas oscuras en zonas ciegas de la proyección 4-vistas (Gengar) e integrar **Hunyuan3D-Paint** como motor opcional de texturizado 3D nativo (`$0` local, 12 GB VRAM / 15 GB RAM), respetando estrictamente Clean Architecture y el **Anti-Monolith Guardrail** (módulos enfocados, sin engordar `setup_blender_projection.py`, `api.py`, `app.js` ni `engine_adapter.py`) para reutilizarlo también desde el repo Pro (que consume `hunyuan3d-local-studio` como submódulo).

## Fase 1 — Limpieza de `FallbackAlbedo` y recarga de librería C++

### 1.1 Recarga del motor C++
* Reiniciar `./run.sh` para asegurar que FastAPI cargue el `cpp/libmesh_retopo.so` actualizado (sin huecos por vértices duplicados).

### 1.2 Erosión topológica en el subpaquete `projection/`
* **Problema:** En `FallbackAlbedo`, la difusión laplaciana sobre el grafo de aristas toma color de vértices válidos pegados al borde de oclusión (base de púas y zona inferior entre patas), arrastrando el sombreado oscuro del pliegue hacia toda la zona ciega.
* **Cambios modulares requeridos:**
  1. **`studio/infrastructure/blender/projection/config.py`:** Agregar `fallback_erode_rings: int = 2`.
  2. **`studio/infrastructure/blender/setup_blender_projection.py`:** Exponer `FALLBACK_ERODE_RINGS = 2` en los defaults superiores (dentro de los primeros 3.500 caracteres) y flag CLI `--fallback-erode-rings`, delegando al subpaquete `projection/`.
  3. **`studio/infrastructure/blender/projection/vertex_attributes.py`:** Antes de iniciar la difusión laplaciana de `FallbackAlbedo`, aplicar una **erosión topológica de `fallback_erode_rings` anillos** sobre la máscara de vértices válidos (un vértice deja de ser fuente válida si tiene algún vecino inválido en el grafo de aristas; repetir `N` veces). Difundir desde esa máscara erosionada para heredar el color limpio del cuerpo y no el pliegue oscuro.
  4. **Test rápido (`tests/test_blender_image_math.py`):** Agregar test unitario puro (sin Blender headless) validando la erosión de anillos sobre un grafo de aristas sintético.

## Fase 2 — Integración de `Hunyuan3D-Paint` (Adaptador Opcional)

### 2.1 Instalación y compilación local (`~/Hunyuan3D-2/venv`)
1. Verificar/compilar las extensiones de textura dentro del `venv` actual sin romper versiones de PyTorch/CUDA:
   * `hy3dgen/texgen/custom_rasterizer` (`pip install -e .` o `python setup.py install`).
   * `hy3dgen/texgen/differentiable_renderer` (`mesh_inpaint_processor` / `compile_mesh_painter.sh`).
2. Descargar/verificar caché local de `tencent/Hunyuan3D-2` (`hunyuan3d-paint-v2-0` o variante compatible).

### 2.2 Arquitectura Modular (reutilizable en Free y Pro)
1. **Dominio (`studio/domain/`):**
   * Agregar `TextureMode(str, Enum)`: `"blender_4view"` *(default actual)* y `"hunyuan_paint"`.
   * Definir puerto `TextureGeneratorPort` con:
     `paint_mesh(mesh_path: Path, reference_images: list[Path], output_dir: Path) -> Path` (retorna `.glb` / `.obj` + albedo PNG).
2. **Infraestructura (`studio/infrastructure/hunyuan/`):**
   * **`variants.py`:** Registrar la configuración de rutas/pesos de `Hunyuan3D-Paint`.
   * **`paint_adapter.py` (módulo nuevo, no engordar `engine_adapter.py`):** Implementar `HunyuanPaintAdapter(TextureGeneratorPort)` con carga **lazy**.
   * **Gestión estricta de memoria (12 GB VRAM / 15 GB RAM):**
     * Antes de instanciar Paint, ejecutar teardown completo del generador de geometría (`del pipeline`, `gc.collect()`, `torch.cuda.empty_cache()`, `torch.cuda.ipc_collect()`).
     * Cargar `Hunyuan3DPaintPipeline` en `torch.float16` con *CPU offload* (`enable_model_cpu_offload()` si existe en la API).
     * Al finalizar, descargar el pipeline de Paint y liberar VRAM/RAM.
   * **Entrada/Salida:** Recibir la malla ya retopologizada por `quad_cpp` + imagen frontal normalizada (y vistas auxiliares si aplica); guardar `.glb` + albedo PNG en `outputs/<uuid>/`.
3. **Aplicación y Web (respetando módulos separados):**
   * **`studio/application/dtos.py` y `generate_model.py`:** Propagar `texture_mode` (default `"blender_4view"` para mantener 100% compatibilidad).
   * **`studio/infrastructure/web/routes_generation.py` y `schemas.py`** *(no en `api.py`)*: Aceptar `texture_mode` en `POST /api/generate`.
   * **Frontend (`index.html` + `studio/infrastructure/web/static/js/`):** Agregar selector **"Texturizado"** (`Blender 4-Vistas (CPU rápido)` / `Hunyuan3D-Paint (IA 3D alta precisión)`) en modos orgánicos (`base`, `mini`, `mv`, `turnaround`), cableado en `dom_state.js`, `prefs.js` (`localStorage`) y `api_actions.js`, dejando `app.js` intacto como bootstrap.

## Criterios de Verificación
1. **Tests:** `test_app.py` (12/12) y `tests/` completos en verde, incluyendo el nuevo test rápido de erosión topológica en `tests/test_blender_image_math.py` y tests unitarios con mock en `tests/test_paint_adapter.py`.
2. **Fase 1 (Gengar):** La vista inferior y las púas dorsales en `blender_4view` ya no arrastran sombras oscuras desde los bordes de oclusión.
3. **Fase 2 (Benchmark real en RTX 3060 12 GB / 15 GB RAM):**
   * Ejecutar `texture_mode="hunyuan_paint"` sobre **Gengar** y **Humano + Perro** sin OOM.
   * Confirmar alineación correcta de rostro, pelo y zonas inferiores/traseras sobre la malla retopologizada.