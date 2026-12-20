# PRO_01_HUMANOID_MPFB2_SPEC — Personajes Modulares y Equipos (`game_humanoid` + MPFB2)

**Repositorio:** Pro (`studio-3d-pro`, privado con `hunyuan3d-local-studio` como Git Submodule)  
**Prerrequisito:** `GAME_READY_SPEC.md` (Fase 1 y 2 completadas).  
**Objetivo:** Implementar el modo `game_humanoid` 100% en **Blender 5.2 headless** usando **MPFB2** (MakeHuman para Blender) para generar equipos de personajes con distintas alturas/contexturas que comparten ropa separada, paleta de colores RGB y el mismo esqueleto (animaciones compartidas en Godot/Unity/Unreal).

---

## 1. Instalación de MPFB2 en Blender 5.2

* Instalar la extensión oficial **MPFB2** (`MakeHuman Plugin For Blender 2`) en el directorio de addons de Blender 5.2 y habilitarla por script (`bpy.ops.preferences.addon_enable(...)`) o vía `blender --command extension install`.
* Guardar el catálogo base de prendas modulares (top, bottom, calzado, capa opcional) y sus máscaras **Color ID (RGB)** en `assets/wardrobe/`.

---

## 2. Arquitectura Modular (`pro_studio/`)

1. **Dominio (`pro_studio/domain/humanoid_vos.py`):**
   * `HumanoidSpec(frozen=True)`:
     * `height_m: float` (`1.40 .. 2.15`)
     * `weight: float` (`0.0 .. 1.0`)
     * `muscle: float` (`0.0 .. 1.0`)
     * `gender: float` (`0.0 .. 1.0`)
     * `outfit_preset: str` (ej. `"sport_kit"`, `"tactical"`, `"casual"`)
     * `primary_hex: str`, `secondary_hex: str`, `accent_hex: str`
     * `bake_team_colors: bool = False` (`False` = exporta máscara RGB para cambiar colores en tiempo real en el motor; `True` = hornea colores en el albedo)
     * `rig_preset: Literal["mixamo", "rigify_game"] = "mixamo"`
     * `socket_accessories: dict[str, Path]` (opcional: props/cascos generados por `game_creature` para enganchar a huesos como `head` o `spine_03`).

2. **Infraestructura (`pro_studio/infrastructure/blender_humanoid/`):**
   Dividir en módulos pequeños (Anti-Monolith):
   * `body_builder.py`: Invoca la API Python de MPFB2 para instanciar el *Base Mesh* en **A-Pose**, aplica `height_m`, `weight`, `muscle`, `gender` y adjunta el rig estándar (`mixamo` o `rigify_game`).
   * `wardrobe_fitter.py`: Carga las prendas de `assets/wardrobe/<outfit_preset>/`, aplica modificador **`Surface Deform`** respecto al cuerpo base para adaptarlas a la nueva contextura, aplica el modificador y ejecuta **`Data Transfer`** (*Vertex Groups*, `POLYINTERP_NEAREST`) para copiar los pesos del esqueleto automáticamente.
   * `cloth_tagging.py`: Para prendas sueltas (capas/polleras), conserva quads uniformes y exporta el *Vertex Group* `cloth_pin` para simulación de tela en el motor.
   * `color_mask_baker.py`: Si `bake_team_colors=True`, combina el albedo neutro (pliegues/AO) con la máscara RGB (`R=primary`, `G=secondary`, `B=accent`) en NumPy; si es `False`, empaqueta la máscara RGB en el `.glb`.
   * `export_humanoid.py`: Engancha accesorios en *sockets*, verifica pivote `(0, 0, 0)` y exporta `.glb` universal (Y-up, metros, rig + pesos + materiales).

3. **API y UI (`pro_studio/api/pro_routes.py` y `pro_studio/ui/`):**
   * Endpoint `POST /api/pro/game-humanoid` recibiendo `HumanoidSpec`.
   * Pestaña aislada **"Game Humanoid"** con sliders de altura/contextura, selector de uniforme, 3 *color pickers* de equipo y selector de motor.

---

## 3. Criterios de Verificación

1. **Test headless:** Generar 2 personajes con distinta altura (`1.60 m` y `1.95 m`) y distinto peso usando el mismo `outfit_preset`.
2. **Validación en `.glb`:**
   * Ambos `.glb` poseen exactamente la misma lista y jerarquía de huesos (*bones*).
   * Todas las prendas tienen *Vertex Groups* asignados y cero atravesamientos (*clipping*) en A-Pose.
   * Importables directamente en Godot 4, Unity y Unreal 5 compartiendo la misma animación.