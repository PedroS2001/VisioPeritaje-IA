---
name: visio-cowork-delivery
description: >-
  Use this skill at the end of every sub-task (0.1 to 7.3) to verify outputs,
  create atomic conventional commits, update docs/PLAN_FASE_2.md, log Co-Work
  decisions in docs/bitacora_cowork_fase2.md, or collect Entrega 2 silicon evidence.
---

# Protocolo de Entrega Progresiva Co-Work y Evidencia de Silicio

Procedimiento obligatorio de cierre por cada sub-tarea de [PLAN_FASE_2.md](../../docs/PLAN_FASE_2.md) para proteger el 30% de la rúbrica (repositorio progresivo + app en vivo) y alimentar el informe PDF final.

## 1. Ritual de Cierre por Sub-tarea (`0.1 -> 7.3`)

Antes de dar por terminada una sub-tarea:

1. **Verificación técnica real:** ejecutar el comando exacto definido en la sub-tarea (`docker compose`, `pytest`, `ruff`, `alembic`, `npm run build`, `curl` / `browser`) y confirmar resultado verde después de la última edición.
2. **Higiene de Git:**
   - Revisar `git status -s` y `git diff --staged` antes de commitear.
   - Confirmar que no haya `.env`, secretos, `node_modules/`, `.venv/` ni binarios pesados.
   - Hacer **commit atómico** con el prefijo Conventional Commits indicado en el plan (prohibido agrupar múltiples fases en un solo commit).
3. **Actualización del Plan:** marcar `[x]` la sub-tarea completada en `docs/PLAN_FASE_2.md` cuando todos sus entregables y verificación estén cumplidos.
4. **Registro en Bitácora (`docs/bitacora_cowork_fase2.md`):** anotar brevemente cuando exista una decisión relevante, un cambio respecto al diseño inicial o un fallo de la IA detectado y corregido por el equipo (insumo directo para la Sección 6 del informe PDF).

## 2. Inventario de "Evidencia de Silicio" (`docs/evidencia_entrega_2/`)

A medida que avancen las fases 2 a 7, guardar en `docs/evidencia_entrega_2/`:
- **Logs reales de servidor/terminal (`HTTP 200`):** payloads JSON recibidos de `analyze-damage` y `settlement/calculate`, latencia en `ms` y conteo de tokens/USD.
- **Capturas de UI (mínimo 3 en desktop + móvil `390x844`):** Login/Bandeja SLA, Asistente Móvil Wireframe 1, Consola del Perito Wireframe 2 (caso `#2026-088412`) y Dashboard FinOps.
- **Evidencia Nielsen (5 heurísticas):** evidencia visual y resultado de prueba funcional.
- **Auditoría OWASP:** salida de `pytest tests/test_security_owasp.py` y `scripts/security_audit_check.py`.
- **Benchmark IA Local:** salida de `scripts/benchmark_local_ollama.py` comparando `Ollama` local vs. `Gemini` Cloud.

## 3. Pasos de Verificación Final (Pre-Entrega)

1. Confirmar con `git log --oneline` un historial limpio y progresivo alineado a las 26 sub-tareas.
2. Confirmar que `README.md` contiene URLs activas en producción (Frontend Vercel, Backend Render, Swagger `/docs`), credenciales demo y pasos de arranque local.
3. Verificar que no existan secretos reales en todo el historial/working tree.
