# Especificación Técnica — Módulo Pixel Art 2D (Versión PRO)

## 1. Propósito y Alcance
El módulo **Pixel Art 2D** de la versión PRO transforma imágenes generadas por IA (ej. desde Gemini Web) en **sprites reales listos para motores de videojuegos 2D** (Godot, Unity), resolviendo los problemas típicos de las imágenes IA (*mixels*, *anti-aliasing*, halos semitransparentes y falta de frames de animación).

### Principio de Aislamiento (Clean Architecture)
- **100% Pipeline 2D:** Corre exclusivamente sobre CPU con `Pillow` + `NumPy` + el adaptador liviano de `RemoveBackground`.
- **Cero acoplamiento 3D:** Nunca instancia Hunyuan3D, Blender, `trimesh` ni consume VRAM 3D.
- **Trabajo independiente:** Posee sus propios Value Objects, Caso de Uso (`ProcessPixelArtUseCase`), router dedicado y pestaña/módulo de UI separado.

---

## 2. Flujo de Trabajo Completo (End-to-End)

1. **Entrada (Generación Artística):** El usuario genera el sprite base en Gemini Web usando el prompt pre-seteado (ver Sección 7) o sube cualquier imagen de personaje/prop.
2. **Bloque A — Limpieza y Pixelado Real:**
   - Eliminación de fondo con IA (reutilizando `bg_remover_adapter.py`).
   - **Alfa binario estricto:** Umbral configurable (`alpha_threshold`, default `128`) para eliminar bordes semitransparentes.
   - **Auto-crop y normalización de lienzo:** Recorte al sujeto real + centrado en lienzo cuadrado con pivote en los pies (`bottom-center` para personajes, `center` para ítems).
   - **Downscale a grilla real (`Pixel Snapping`):** Reducción a resolución exacta (`16x16`, `32x32`, `64x64`, `128x128`) usando cuantización espacial sin difuminado (`NEAREST` / muestreo por bloque dominante).
   - **Cuantización de paleta:** Reducción a `8`, `16`, `32` o `64` colores (o paleta preset: `PICO-8`, `GameBoy`, `Endesga 32`, `SNES`), con opción de *Dithering* (`none` / `floyd-steinberg` / `bayer`).
   - **Auto-Outline (1 px):** Contorno automático opcional de 1 píxel alrededor de la silueta (color negro `#000000` o tono más oscuro de la paleta).
3. **Bloque C — Animación Procedural y Empaquetado:**
   - Generación automática de ciclos básicos (`idle`, `walk`, `run`) a partir del sprite base limpio.
   - Empaquetado en un único `spritesheet.png` + manifiesto `spritesheet.json`.
   - Preview animado en loop directo en el navegador antes de descargar.

---

## 3. Animaciones Procedurales (Personajes)

Para el MVP, el motor procedural segmenta el sprite limpio en zonas proporcionales (ajustables por el usuario si hace falta) y desplaza bloques de píxeles manteniendo la grilla intacta:

| Animación | Frames | FPS Sugeridos | Lógica Procedural |
| :--- | :---: | :---: | :--- |
| **`idle` (Respiración)** | 4 | 4 FPS | Segmenta torso/cabeza (~65% superior) y desplaza `0, +1, +1, 0` px en `Y` (hacia abajo y vuelve), manteniendo los pies fijos en el suelo. |
| **`walk` / `step` (Caminar)** | 4 | 8 FPS | Segmenta piernas (~30% inferior) en mitad izquierda/derecha. Alterna elevación de `1-2 px` y desplazamiento lateral `±1 px` por paso, con *bobbing* de `1 px` en el torso. |
| **`run` (Correr)** | 4 a 6 | 12 FPS | Aplica leve inclinación (*shear* horizontal de `1 px` en torso superior), rebote vertical de `2 px` y zancada más amplia en piernas. |

> **Nota sobre animaciones complejas (`attack`, `cast`, `hurt`):** Se realizan manualmente (ej. Aseprite) o mediante flujo híbrido (generar hoja con IA y pasarla solo por el limpiador/empaquetador del Bloque A).

---

## 4. Formatos de Exportación para Motores

Cada ejecución devuelve un paquete descargable (`.zip` o archivos individuales):

1. **`sprite_base.png`**: Sprite individual limpio en resolución real (`NxN`, RGBA con alfa binario).
2. **`spritesheet.png`**: Tira ordenada por filas:
   - Fila 0: `idle`
   - Fila 1: `walk`
   - Fila 2: `run`
3. **`spritesheet.json`**: Metadatos listos para importar en **Godot (`SpriteFrames`)** o **Unity (`Sprite Editor`)**:
   ```json
   {
     "meta": {
       "image": "spritesheet.png",
       "frame_width": 64,
       "frame_height": 64,
       "pivot": { "x": 0.5, "y": 1.0 },
       "palette_colors": 32
     },
     "animations": {
       "idle": { "row": 0, "frames": 4, "fps": 4, "loop": true },
       "walk": { "row": 1, "frames": 4, "fps": 8, "loop": true },
       "run":  { "row": 2, "frames": 4, "fps": 12, "loop": true }
     }
   }
   ```

---

## 5. Diseño de Arquitectura (Clean Architecture)

- **Dominio (`studio/domain/pixel_art.py`):**
  - `SpriteResolution(int, Enum)`: `16`, `32`, `64`, `128`.
  - `AssetCategory(str, Enum)`: `CHARACTER_SIDE`, `CHARACTER_TOPDOWN`, `ITEM_PROP`.
  - `PixelArtConfig(frozen=True)`: resolución, paleta, cantidad de colores, dithering, `outline_enabled`, `alpha_threshold`, `generate_animations` (`idle`, `walk`, `run`).
- **Infraestructura (`studio/infrastructure/pixel_art/`):**
  - `pixel_cleaner.py`: Alfa binario, auto-crop, pixel snapping, cuantización de paleta y auto-outline.
  - `procedural_animator.py`: Generación de frames `idle`, `walk`, `run` con NumPy.
  - `spritesheet_packer.py`: Ensamblado de `spritesheet.png` y serialización de `spritesheet.json`.
- **Aplicación (`studio/application/use_cases/process_pixel_art.py`):**
  - `ProcessPixelArtUseCase`: Orquesta `bg_remover_adapter` -> `pixel_cleaner` -> `procedural_animator` -> `spritesheet_packer`.
- **Web / API (`studio/infrastructure/web/routes_pixel_art.py` + `static/js/pixel_art.js`):**
  - `POST /api/pro/pixel-art/process`
  - UI dedicada con preview en zoom `image-rendering: pixelated` y reproductor animado de `idle` / `walk` / `run`.

---

## 6. Roadmap Futuro (Fase 2 — Post-MVP)
- **Normal Maps 2D automáticos:** Generación de mapa de normales para iluminación dinámica 2D en Godot/Unity.
- **Recolor por Paleta (Skins 2D):** Swapping de colores indexados para crear variantes de enemigos/ropa con un clic.
- **Puente 3D -> 2D (Técnica *Dead Cells*):** Renderizado ortográfico de animaciones del rig 3D PRO directo hacia este limpiador Pixel Art para automatizar también ataques y habilidades.

---

## 7. Prompt Pre-Seteado para Gemini Web (Generación de Imagen Base)

Usar este prompt en Gemini Web para generar la imagen inicial limpia antes de pasarla por el módulo:

```text
Create a crisp 2D retro pixel art game sprite of [DESCRIPCIÓN DEL PERSONAJE, ROPA Y ACCESORIOS — o "the character from the attached reference photo"], designed for a 16-bit / 32-bit indie video game.

VIEW & POSE (STRICT):
- Perspective: [ELEGIR UNA: "Strict 2D side-scroller profile view facing right" / "Classic 2D top-down RPG front view"].
- Pose: Neutral standing idle pose, full body visible from head to feet, feet clearly separated and planted flat on an invisible horizontal line, arms relaxed at sides (no overlapping limbs, no action poses, no foreshortening).
- Clear silhouette: Distinct separation between head, torso, and legs so the sprite can be cleanly animated.

PIXEL ART STYLE RULES:
- Authentic crisp pixel art aesthetic (clean 32x32 or 64x64 sprite proportions), sharp pixel edges, limited cohesive color palette (16 to 32 colors), clean dark 1-pixel outer outline.
- Flat, even game-sprite shading with clear color blocks—NO soft gradients, NO blur, NO anti-aliasing, NO realistic lighting, NO glow effects, NO 3D rendering.

BACKGROUND & FRAMING:
- Centered full-body character filling ~75% of the frame with generous empty margin around all sides.
- Solid, completely uniform flat mid-gray background (#808080) with ZERO floor shadow, ZERO ground tiles, ZERO grid lines, ZERO text, ZERO UI elements, and ZERO props on the floor.
```