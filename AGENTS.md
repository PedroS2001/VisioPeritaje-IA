# Reglas Globales del Proyecto — VisioPeritaje IA (`AutoClaim Vision AR`)

Monorepo de peritaje vehicular por visión artificial y liquidación determinística:
- **Backend:** Python 3.12 + FastAPI + Pydantic v2 + SQLAlchemy 2 Async + Alembic
- **Frontend:** React 19 + TypeScript + Vite + Tailwind CSS
- **Persistencia y Caché:** PostgreSQL 16 + `pgvector` (HNSW) + Redis 7 + MinIO/S3 (`StorageAdapter`)

## Invariantes Arquitectónicos Innegociables

1. **Frontera Quirúrgica IA vs. Determinismo:**
   - El contrato VLM (`VisionDamageAssessmentResponse`) debe usar `extra="forbid"` y tener **CERO campos monetarios** (prohibido devolver precios, horas, montos, franquicias o sumas desde el VLM).
   - El 100% de los cálculos financieros (Baremo CESVI, repuestos OEM por VIN, franquicia, Destrucción Total `>= 80.00%`, SLA Art. 56 Ley 17.418) se ejecuta en Python con `decimal.Decimal` (`ROUND_HALF_UP`) y columnas SQL `NUMERIC(14,2)`. Nunca usar `float` para importes ni porcentajes financieros.

2. **Barrera Forense a Costo USD 0:**
   - Ningún proveedor VLM puede ser invocado antes de superar las validaciones forenses en CPU: MIME/magic bytes, tamaño `<= 15 MB`, hash inmutable `SHA-256`, OpenCV varianza Laplaciana `> 100`, brillo medio `> 30`, metadatos EXIF, análisis ELA y normalización WebP `1024x1024`.

3. **Estrategia "Local-Ready" Real:**
   - Todos los proveedores VLM (`gemini`, `local_ollama`, `mock`) deben implementar `VLMProviderInterface` y conmutarse exclusivamente por `LLM_BACKEND` sin alterar la lógica de negocio ni de liquidación.

4. **Seguridad OWASP, Privacidad y Multi-Tenant:**
   - **Aislamiento RLS:** toda sesión SQL debe inyectar `SET LOCAL app.tenant_id` y respetar RBAC estricto (`TALLER`, `PERITO_AUDITOR`, `GERENTE_ANTIFRAUDE`).
   - **OWASP LLM01:** todo texto no confiable (denuncia, OCR, presupuesto) debe encapsularse en `<untrusted_document_text>` y validarse contra esquemas Pydantic cerrados.
   - **OWASP API3:** prohibido hardcodear secretos o API keys; nunca exponer stack traces crudos en respuestas HTTP al cliente.
   - **OWASP API4:** rate limiting en Redis por IP/usuario (`HTTP 429`), tope de `USD 0.025`/siniestro y Circuit Breaker hacia DLQ (`dlq:vlm_failed`).
   - **Ley 25.326 (Privacidad):** difuminado de rostros/PII en imágenes y enmascaramiento de datos personales en logs y prompts.

5. **Disciplina de Entrega y Git:**
   - Trabajar en commits atómicos siguiendo Conventional Commits según las sub-tareas de [PLAN_FASE_2.md](docs/PLAN_FASE_2.md) (prohibido el commit único masivo).
   - Nunca commitear `.env`, credenciales reales, `node_modules/`, `.venv/` ni binarios pesados (`*.pdf` u otros artefactos ignorados).

## Fuentes de Verdad del Repositorio

- Hoja de ruta y verificación por sub-tarea: `docs/PLAN_FASE_2.md`
- Especificación técnica completa (Entrega 1): `docs/Expediente_Completo_VisioPeritaje_IA.md`
- Devolución docente (compresión WebP en cliente): `docs/devolucion_profesor.txt`
- Skills especializadas bajo demanda: `.agents/skills/`
- Perfiles de subagentes de auditoría y pruebas: `.agents/subagents/`
