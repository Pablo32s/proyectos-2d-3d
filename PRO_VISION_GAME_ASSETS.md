# Visión Principal — Hunyuan3D Local Studio (Versión PRO)

## Propósito
Mientras que la versión **Free** se enfoca en generación general, utilidades 2D rápidas (Remove Background) e impresión 3D (FDM/SLA), la versión **PRO** está dedicada exclusivamente a la **producción de assets listos para motores de videojuegos** (Godot, Unity, Unreal Engine).

El foco no es generar "esculturas estáticas", sino **activos modulares, optimizados y reutilizables**: personajes, vestimenta, props/objetos y sprites 2D.

---

## Principio Arquitectónico: Aislamiento Estricto de Pipelines
Cada categoría de asset tiene matemática, topología y formatos de salida incompatibles entre sí. Por regla de arquitectura, **nunca se mezclan pipelines ni resultados**:
- **Pipeline 3D Personajes & Vestimenta:** Quads, rig estándar, skinning y capas modulares.
- **Pipeline 3D Objetos / Props:** Malla optimizada (low/mid-poly), colisionadores simples y texturas PBR.
- **Pipeline 2D Pixel Art:** Procesamiento estrictamente 2D (sin motores 3D), paletas indexadas, alfa binario y sprite sheets.

---

## Concepto Central 3D: Sistema Modular de Avatares (Estilo Roblox / Fortnite)
En lugar de regenerar un personaje completo desde cero cada vez que cambia un detalle, el flujo PRO adopta el paradigma de la industria de juegos modernos:

1. **Base Mesh & Rig Estándar:**
   - Un cuerpo base limpio en quads con esqueleto/rig unificado (compatible con Mixamo / Humanoid de Unity / Skeleton3D de Godot).
   - Todas las animaciones (Idle, Walk, Run, Jump) se reutilizan automáticamente sobre cualquier personaje que comparta esta base.

2. **Vestimenta y Accesorios como Capas Independientes:**
   - La ropa (remeras, pantalones, armaduras), el pelo y los accesorios se generan o adaptan como **mallas separadas** ajustadas al cuerpo base.
   - Transferencia automática de pesos (*weight transfer*) desde el cuerpo base hacia la prenda para que se deforme correctamente al animar.
   - Sistema de *sockets* (puntos de anclaje en manos, cabeza, espalda) para equipar armas, mochilas, lentes o sombreros.

3. **Variaciones Rápidas (Skins / Recolors):**
   - Cambio de colores, patrones y materiales PBR (Albedo, Roughness, Metallic, Normal) sin tocar ni regenerar la geometría.
   - Exportación directa a `.glb` / `.fbx` listos para importar en el motor con escala real (metros), pivote en los pies (`Z=0` / `Y=0`) y LODs opcionales.