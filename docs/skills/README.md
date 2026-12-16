# Índice de Customizaciones Co-Work (Skills, Reglas y Subagentes)

Este directorio documenta para auditoría académica cómo evolucionaron las 3 skills genéricas de ejemplo propuestas en `docs/Soluciones_Guia_Entrega_2_Alumnos_2027.docx` hacia una arquitectura real de **reglas siempre activas + 7 skills de dominio descubribles por Antigravity + 2 subagentes especializados**.

## Evolución desde los Ejemplos de la Cátedra

| Ejemplo de Guía | Implementación Real en `VisioPeritaje-IA` | Por qué se adaptó |
| :--- | :--- | :--- |
| Reglas transversales básicas | [`AGENTS.md`](../../AGENTS.md) | Invariantes globales siempre cargados en cada turno (frontera `Decimal`/Pydantic sin dinero, barrera USD 0, RLS/OWASP y disciplina de commits). |
| `SKILL_arquitectura.md` | [`.agents/skills/visio-domain-contracts/SKILL.md`](../../.agents/skills/visio-domain-contracts/SKILL.md) | Especifica contratos cerrados `VisionDamageAssessmentResponse`, `NUMERIC(14,2)`, reglas exactas de Baremo CESVI, DT 80% y los 4 casos demo. |
| *(Nueva — corazón técnico)* | [`.agents/skills/visio-forensics-antifraud/SKILL.md`](../../.agents/skills/visio-forensics-antifraud/SKILL.md) | Estandariza compresión WebP en cliente (devolución docente), pipeline CPU (OpenCV/EXIF/ELA/SHA-256/blur PII) y búsqueda HNSW `pgvector` 768d. |
| `SKILL_ia_local.md` | [`.agents/skills/visio-vlm-local-ready/SKILL.md`](../../.agents/skills/visio-vlm-local-ready/SKILL.md) | Agrega Strategy `VLMProviderInterface` (`gemini`/`local_ollama`/`mock`), backoff+jitter, Circuit Breaker Redis -> DLQ y benchmark SLM para Sección 7. |
| `SKILL_seguridad.md` | [`.agents/skills/visio-owasp-security/SKILL.md`](../../.agents/skills/visio-owasp-security/SKILL.md) | Mapea controles concretos en código para `LLM01`, `API3`, Privacidad Ley 25.326 y `API4` + headers HTTP y RLS/RBAC. |
| *(Nueva — 20% rúbrica UX)* | [`.agents/skills/visio-ux-nielsen/SKILL.md`](../../.agents/skills/visio-ux-nielsen/SKILL.md) | Fija fidelidad a Wireframes 1 y 2, las 5 heurísticas verificables de Nielsen y pruebas en desktop + móvil `390x844`. |
| *(Nueva — 30% rúbrica entrega)* | [`.agents/skills/visio-cowork-delivery/SKILL.md`](../../.agents/skills/visio-cowork-delivery/SKILL.md) | Asegura verificación por sub-tarea, commits progresivos atómicos, actualización del plan y recolección de "evidencia de silicio". |
| *(Nueva — cierre de iteración)* | [`.agents/skills/visio-bitacora-commit/SKILL.md`](../../.agents/skills/visio-bitacora-commit/SKILL.md) | Automatiza el cierre rápido de iteraciones: revisión de diff e higiene Git, commit atómico Conventional Commits y registro incremental en `docs/bitacora_cowork_fase2.md` alineado a la plantilla del **Punto 7 (`07 · Evidencia de Co-Work`)** de `docs/CoWork_2027_Guia.docx`. |

## Subagentes Especializados

Definidos en [`.agents/subagents/README.md`](../../.agents/subagents/README.md):
- **`red-team-auditor`** ([red-team-auditor.md](../../.agents/subagents/red-team-auditor.md)): auditoría adversarial solo lectura al cierre de Fases 1, 3, 4 y 6.
- **`edge-test-engineer`** ([edge-test-engineer.md](../../.agents/subagents/edge-test-engineer.md)): diseño y ejecución de suites `pytest` de casos borde y resiliencia.
- **`browser` / `research`** *(nativos)*: verificación visual E2E de Nielsen en UI real y consultas puntuales sobre el expediente técnico.
