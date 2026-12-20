# GAME_READY_SPEC — Arquitectura Repo Pro + Pipelines Game-Ready

## 1. Arquitectura de Repositorios (Git Submodule)

El proyecto **Pro** vivirá en un repositorio privado independiente en GitHub y consumirá el repositorio público (**Free**) como un **Git Submodule** en la carpeta `hunyuan3d-local-studio/` en modo solo lectura para evitar duplicación de código y fugas accidentales.

### Estructura de carpetas del Repo Pro
```text
studio-3d-pro/
├── hunyuan3d-local-studio/         # Git Submodule apuntando al repo público (CSG + 4-vistas + quad_cpp)
├── assets/
│   ├── base_meshes/                # Base Mesh humanoide en A-Pose con Rigify/Mixamo y Shape Keys
│   └── wardrobe/                   # Prendas modulares (remera, pantalón, botas, capa) + máscaras RGB
├── pro_studio/
│   ├── api/
│   │   └── pro_routes.py           # Endpoints exclusivos Pro (/api/pro/generate-prompt, /api/pro/game-creature, /api/pro/game-humanoid)
│   ├── domain/
│   │   ├── game_presets.py         # Presets de triángulos, escala y exportación (Universal GLB, Godot, Unity, Unreal)
│   │   └── prompt_templates.py     # Plantillas de turnaround 2x2 para Gemini por tipo de entidad
│   ├── infrastructure/
│   │   ├── gemini_client.py        # Generación de prompt / turnaround sheet vía API de Gemini
│   │   ├── blender_game_creature.py # Headless Blender 5.2: Bake PBR High-to-Low (Normal/AO) + Export .glb/.fbx
│   │   └── blender_game_humanoid.py # Headless Blender 5.2: Ensamblador modular (Shape Keys + Surface Deform + Data Transfer + Rig)
│   └── ui/
│       └── pro_index.html          # UI con 4 modos aislados (CSG, Orgánico 3D Print, Game Creature, Game Humanoid)
├── app_pro.py                      # Entrypoint FastAPI que monta hunyuan3d-local-studio + pro_studio
└── README.md
```

### Regla de oro del submódulo
* **Nunca modificar archivos dentro de `hunyuan3d-local-studio/` desde el repo Pro.**
* Las mejoras al motor base (`csg.py`, `quad_cpp`, `setup_blender_projection.py`) se realizan en el repo público y se sincronizan en el Pro con:
  ```bash
  git submodule update --remote --merge
  ```

---

## 2. Selector Principal de Modos (4 Modos Aislados)

Para evitar mezclar opciones incompatibles en un mismo formulario, la UI del repo Pro separa el flujo en 4 modos independientes:

| Modo | Origen | Uso principal | Salida |
| :--- | :--- | :--- | :--- |
| `csg` | Submódulo `hunyuan3d-local-studio` | Piezas CAD, llaveros, logos con cantos exactos. | `.stl` *manifold* |
| `organic_print` | Submódulo `hunyuan3d-local-studio` | Figuras coleccionables de alta densidad (impresión 3D). | `.stl` / `.obj` + `.blend` |
| `game_creature` | **Pro** | Criaturas, monstruos, animales y props únicos desde 4 vistas IA. | `.glb` *low-poly* + PBR (Albedo, Normal, AO) |
| `game_humanoid` | **Pro** | Personajes humanos y equipos modulares con ropa intercambiable y rig compartido. | `.glb` riggeado + máscaras RGB de color |

---

## 3. Estándar de Exportación por Motor (`target_engine`)

Un solo pipeline de exportación cubre los 3 motores principales usando **`.glb` (glTF 2.0)** como estándar universal:

| Valor | Formato principal | Opcional | Configuración clave |
| :--- | :--- | :--- | :--- |
| `universal_glb` *(default)* | `.glb` | — | Y-up, escala en metros, Normal OpenGL (`+Y`), pivote en pies `(0, 0, 0)`. |
| `godot` | `.glb` | — | Idéntico a `universal_glb` (estándar nativo de Godot 4). |
| `unity` | `.glb` | `.fbx` | Si se activa `.fbx`, exportar con `path_mode='COPY'` y texturas embebidas. |
| `unreal` | `.glb` | `.fbx` | UE5 auto-escala `m -> cm` e invierte el canal verde del Normal Map al importar glTF. |

---

## 4. Modo `game_creature` (Criaturas, Animales y Props desde IA)

Reutiliza el núcleo de 4 vistas + Hunyuan3D-2 de `hunyuan3d-local-studio` y lo optimiza para tiempo real en CPU headless (0 VRAM extra).

### Pipeline Paso a Paso (`blender_game_creature.py`)
1. **Generación High-Poly:** Malla original de Hunyuan3D-2 (`HighPolyMesh`).
2. **Retopología Low-Poly (`quad_cpp`):**
   * `criatura` / `animal`: `target_faces = 5000..6000` quads ($\approx 10.000 - 12.000$ triángulos).
   * `prop` / `objeto`: `target_faces = 1500..2000` quads ($\approx 3.000 - 4.000$ triángulos).
   * Exportar con `crease_angle_deg = 180.0` (suavizado continuo para evitar costuras en el Normal Map).
3. **Proyección de Albedo:** 4 cámaras ortográficas + `VisMask` (`BVHTree`) + bake `EMIT` + *inpainting* UV + limpieza de bordes + `chroma_boost` (o `Hunyuan3D-Paint` si está activo).
4. **Bake PBR High-to-Low (Cycles CPU):**
   * **Normal Map (`2048x2048`, Non-Color):** `type='NORMAL'`, `use_selected_to_active=True` (`HighPolyMesh` $\rightarrow$ `LowPolyMesh`), `cage_extrusion = 0.02`, `max_ray_distance = 0.05`.
   * **Ambient Occlusion (`2048x2048`, Non-Color):** `type='AO'`, `samples = 16`.
   * **Material PBR final:** Conectar `Albedo`, `Normal Map` y `Roughness` base (`0.55` estilizado / `0.45` plástico-cuero).
5. **Exportación:** Pivote en `(0, 0, 0)`, escala aplicada (`1, 1, 1`), `bpy.ops.export_scene.gltf(export_format='GLB', export_yup=True, export_apply=True)`.

### Generador de Prompts con Variables (Gemini — `prompt_templates.py`)
El backend inyecta automáticamente la pose según `entity_type`:
* `criatura`: `"neutral symmetrical standing pose with limbs, tail, and accessories clearly separated from the torso"`
* `animal`: `"neutral standing quadruped pose with all four legs clearly separated and visible from every angle"`
* `prop`: `"centered symmetrical neutral orientation, floating cleanly with no ground contact shadows"`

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

---

## 5. Modo `game_humanoid` (Personajes Humanos y Equipos Modulares)

Diseñado para crear múltiples personajes que comparten uniforme, ropa o animaciones sin regenerar el cuerpo entero en IA cada vez. Trabaja 100% en **Blender 5.2 headless** sobre un cuerpo base paramétrico.

### Arquitectura Modular (`blender_game_humanoid.py`)
1. **Cuerpo Base Paramétrico ("desnudo" en A-Pose):**
   * *Base Mesh* estándar (propio o vía **MPFB2 / MakeHuman**) con esqueleto **Rigify / Mixamo** pre-armado y pesos pintados.
   * Parámetros de entrada: `height_m` (altura en metros), `build` (contextura/peso), `musculature`, `proportions` (controlados por *Shape Keys*).
2. **Ropa Separada y Adaptación Automática:**
   * Cada prenda (`top`, `bottom`, `footwear`, `cape/accessory`) es una malla independiente con topología de quads limpia.
   * Al variar las *Shape Keys* del cuerpo base, el script aplica un modificador **`Surface Deform`** (o `Mesh Deform`) sobre cada prenda para ajustarla automáticamente a la nueva altura y contextura sin intersecciones, y luego aplica el modificador.
   * **Cloth Simulation (solo prendas sueltas):** La ropa ajustada (remeras, pantalones) sigue al esqueleto sin física para proteger los FPS. Solo prendas sueltas (capas, polleras largas, bufandas) se exportan con densidad de quads preparada y un *Vertex Group* de anclaje (`cloth_pin`) para simulación en el motor.
3. **Transferencia Automática de Rigging (Bones):**
   * El esqueleto del cuerpo base ya viene listo. Para cada prenda acoplada, el script ejecuta un modificador **`Data Transfer`** (*Vertex Groups*, `POLYINTERP_NEAREST`) desde el cuerpo base hacia la prenda y la emparenta al *Armature*.
   * Todos los personajes generados comparten la misma jerarquía de huesos, permitiendo reutilizar el 100% de las animaciones en Godot, Unity y Unreal.
4. **Personalización de Colores de Equipo (Sin regenerar texturas):**
   * Cada prenda usa un **Albedo neutro** (costuras, pliegues y AO en escala de grises) + una máscara **Color ID (RGB)**:
     * `R` = Color primario del equipo
     * `G` = Color secundario
     * `B` = Detalles / ribetes / números
   * El script permite hornear la paleta elegida (`primary_hex`, `secondary_hex`, `accent_hex`) en el albedo al exportar **o** exportar la máscara RGB intacta para cambiar colores en tiempo real dentro del motor de juegos.
5. **Puente con la IA (Accesorios / Cabezas únicas):**
   * Opcionalmente, permite acoplar props generados con `game_creature` (cascos, máscaras, mochilas, armas) directamente a *sockets* de huesos específicos (`head`, `spine_03`, `hand_r`).

---

## 6. Roadmap de Implementación y Criterios de Verificación

### Orden recomendado
1. **Fase 1:** Crear `studio-3d-pro`, montar `hunyuan3d-local-studio` como *Git Submodule* y levantar `app_pro.py`.
2. **Fase 2:** Implementar **`game_creature`** (reutiliza el 90% del núcleo actual) y validar `.glb` en Godot/Unity/Unreal.
3. **Fase 3:** Implementar **`game_humanoid`** con el cuerpo base, 1 set de ropa de prueba, `Surface Deform`, `Data Transfer` de huesos y paleta RGB.

### Criterios de Verificación
* **Submódulo limpio:** Clonar `studio-3d-pro` con `--recurse-submodules` y levantar `app_pro.py` sin errores de imports.
* **`game_creature`:** Salida `.glb` $\le 12.000$ triángulos para criaturas ($\le 4.000$ para props) con Albedo + Normal Map empaquetados y pivote en `(0, 0, 0)`.
* **`game_humanoid`:** Dos personajes con distinta altura y contextura generados desde el mismo set de ropa comparten exactamente la misma jerarquía de *bones* y reproducen la misma animación sin atravesamientos de malla.