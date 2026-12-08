# Bitácora Viva de Co-Work — Fase 2 (`VisioPeritaje IA`)

Registro cronológico de decisiones técnicas, iteraciones con IA y fallos detectados/corregidos por el equipo humano durante la construcción, verificación y despliegue (insumo directo para la **Sección 6 · Registro Crítico de Co-Work** del informe PDF de Entrega 2).

---

## Tabla Resumen de Herramientas y Roles en Fase 2

| Herramienta / Customización | Propósito en el Proyecto | Criterio de Supervisión Humana |
| :--- | :--- | :--- |
| **Antigravity (`AGENTS.md` + 6 Skills `.agents/skills/`)** | Co-razonamiento arquitectónico, generación incremental alineada a contratos Pydantic/TS, validación OWASP y trazabilidad de commits. | Ningún código se aprueba sin verificar frontera IA/Determinismo, tests ejecutados y diff limpio. |
| **Subagente `red-team-auditor`** | Auditoría adversarial independiente al final de hitos críticos (Fases 1, 3, 4 y 6). | Contrastar cada hallazgo contra código real antes de corregir. |
| **Subagente `edge-test-engineer`** | Construcción y ejecución de suites de casos borde (`79.99%` vs `80.00%`, `pgvector >= 0.88`, Circuit Breaker `429`, `LLM01`). | Exigir cobertura real sin mocks que oculten errores de contrato. |
| **Subagente `browser`** | Auditoría visual de Wireframes 1/2, consola/CORS y las 5 heurísticas de Nielsen en desktop y móvil (`390x844`). | Revisión humana de capturas y flujos de error accionables. |

---

## Registro Cronológico de Iteraciones

### Iteración #1 · Estructuración de Skills Nativas y Subagentes Co-Work (2026-12-08)

- **Contexto / Sub-tarea:** Fase 0 · Preparación previa a `0.1` (`PLAN_FASE_2.md`).
- **Propuesta inicial:** El plan original contemplaba copiar 3 archivos planos en `docs/skills/` (`SKILL_arquitectura.md`, `SKILL_seguridad_owasp.md`, `SKILL_ia_local.md`) siguiendo los ejemplos genéricos de `Soluciones_Guia_Entrega_2_Alumnos_2027.docx`.
- **Intervención y decisión humana:** Se detectó que archivos sueltos en `docs/skills/` no son descubiertos automáticamente por Antigravity (*progressive disclosure*), que ya existían skills genéricas instaladas para Postgres y web moderna, y que faltaba cobertura explícita para el **pipeline forense/antifraude `pgvector`**, la **auditoría UX/Nielsen (20% de la rúbrica)** y el **ritual de commits progresivos + evidencia de silicio (30%)**. Además, se descartó dividir codificación frontend/backend en subagentes paralelos para no desincronizar contratos Pydantic ↔ TypeScript.
- **Resultado implementado:**
  - `AGENTS.md` en raíz con invariantes siempre activos.
  - 6 skills nativas en `.agents/skills/visio-*/SKILL.md` (`visio-domain-contracts`, `visio-forensics-antifraud`, `visio-vlm-local-ready`, `visio-owasp-security`, `visio-ux-nielsen`, `visio-cowork-delivery`).
  - 2 perfiles de subagentes enfocados en verificación (`red-team-auditor` y `edge-test-engineer`) en `.agents/subagents/`.
  - Índice de trazabilidad académica en `docs/skills/README.md`.
