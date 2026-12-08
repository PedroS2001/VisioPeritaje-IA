---
name: visio-ux-nielsen
description: >-
  Use this skill when building or reviewing the React/Vite/Tailwind frontend,
  validating fidelity to Wireframes 1 and 2, auditing the 5 Nielsen heuristics,
  or running desktop and mobile E2E browser checks.
---

# Experiencia de Usuario, Wireframes 1/2 y Heurísticas de Nielsen

Estándar visual y de usabilidad para cubrir el 20% de la rúbrica de Evaluación UX/UI en VisioPeritaje IA.

## 1. Fidelidad a Wireframes y Sistema Visual

- **Estética Enterprise Dark:** respetar la paleta de los wireframes (`#0b1120` fondo principal, `#111827` tarjetas/paneles, bordes sutiles, contraste legible en métricas financieras y badges de estado). Prohibido usar estilos caricaturescos o infantiles.
- **Wireframe 1 — Asistente Guiado de Captura Móvil (`MobileCapturePage` + `GuidedCamera`):**
  - Silueta guía SVG alineada en 5 pasos.
  - Compresión WebP `1024x1024` en navegador (`imageCompressor.ts`) mostrando peso original vs. comprimido (`MB -> KB`) y alerta temprana si la imagen está borrosa/oscura.
  - Formulario estructurado de presupuesto del taller.
- **Wireframe 2 — Consola del Perito Liquidador (`AdjusterConsolePage`):**
  - `DamageCanvas`: visor sobre imagen WebP `1024x1024` con Bounding Boxes SVG interactivos sincronizados con la lista de daños detectados.
  - `OnboardingCompare`: comparativa lado a lado contra fotos de alta de póliza + badge de similitud `pgvector` (`EXC-03`).
  - `CesviAuditPanel`: 3 KPIs superiores de desvío/sobreprecio, tabla de desglose pieza por pieza con estado determinístico, liquidación final homologada (en caso `#2026-088412`: `$1.420.000` taller vs. `$340.000` CESVI, franquicia `$120.000`, neto `$220.000`), barra visual de umbral Destrucción Total `80%`, modal de ajuste manual auditado y acciones de sign-off (`Aprobar` / `Rechazar`).

## 2. Las 5 Heurísticas de Nielsen Verificables (Obligatorio)

Cada heurística debe tener evidencia observable en la UI y captura guardada:

1. **#1 Visibilidad del estado del sistema:** indicadores de progreso por etapas (compresión WebP cliente -> validación forense CPU -> análisis VLM -> liquidación CESVI) y estado activo del proveedor (`Gemini Cloud` vs. `Ollama Local`).
2. **#2 Coincidencia con el mundo real:** terminología aseguradora argentina (*franquicia*, *baremo CESVI*, *paños de pintura*, *destrucción total 80%*, *Art. 56 Ley 17.418*), jamás tracebacks crudos ni códigos internos sin contexto.
3. **#3 Control y libertad del usuario:** botón funcional de cancelación en curso mediante `AbortController` (`src/api/client.ts`) y opción de reiniciar/reemplazar foto o corregir ajuste manual.
4. **#5 Prevención de errores:** chequeo preliminar de nitidez/brillo/tamaño en cliente antes de enviar al backend y bloqueo de envíos incompletos para evitar consumo innecesario de tokens.
5. **#9 Ayuda para reconocer y recuperarse de errores:** componente `ErrorAlert` con mensajes claros y accionables ante `HTTP 422` (foto borrosa/oscura), `HTTP 429` (límite de cuota) o `HTTP 503` (fallo de proveedor IA / derivación a cola manual).

## 3. Pasos de Verificación

1. Ejecutar `npm run build` en `frontend/` sin errores de TypeScript ni Vite.
2. Usar el subagente `browser` para recorrer el flujo completo en desktop (`1440x900`) y viewport móvil (`390x844`): Login -> Bandeja SLA -> Captura/Compresión WebP -> Consola Perito caso `#2026-088412` -> Dashboard FinOps.
3. Verificar cero errores en consola del navegador y cero fallos CORS; guardar capturas en `docs/evidencia_entrega_2/`.
