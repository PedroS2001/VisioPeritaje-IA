# Plan Maestro de Implementación — Fase 2: VisioPeritaje IA (`AutoClaim Vision AR`)

Documento de referencia y seguimiento para la construcción, verificación y despliegue en producción de **VisioPeritaje IA**, basado en la especificación de la Entrega 1 (`docs/Expediente_Completo_VisioPeritaje_IA.md`), la devolución docente (`docs/devolucion_profesor.txt`) y la rúbrica de la Entrega 2 (`docs/Entrega_2_N2.docx`).

---

## 1. Decisiones Técnicas Confirmadas

| Componente | Tecnología / Decisión Confirmada | Justificación y Alcance |
| :--- | :--- | :--- |
| **Frontend SPA / PWA** | **React 19 + TypeScript + Vite + Tailwind CSS** | Despliegue en **Vercel** (tier gratuito). Permite implementar Canvas API en cliente, silueta guía SVG y Bounding Boxes SVG interactivos. |
| **Backend API** | **Python 3.12 (`python:3.12-slim`) + FastAPI + Pydantic v2 + SQLAlchemy 2 Async + Alembic** | Despliegue reproducible con **Docker Compose** en local y **Render** en producción. Rendimiento asíncrono y tipado estricto de contratos. |
| **Base de Datos Híbrida** | **PostgreSQL 16 + extensión `pgvector` (HNSW)** | Local en Docker Compose (`pgvector/pgvector:pg16`); producción en **Supabase** o **Neon**. Transacciones ACID + búsqueda por similitud de cosenos en el mismo motor. |
| **Cola / Rate Limit / Resiliencia** | **Redis 7** | Local en Docker Compose (`redis:7-alpine`); producción en **Upstash Redis** (con fallback seguro en memoria para tests). |
| **Storage de Evidencia** | `StorageAdapter` (**MinIO / S3 / Supabase Storage / Local**) | Separa `evidence-raw/` (original inmutable con `SHA-256`) y `evidence-webp/` (`1024x1024`). |
| **VLM Principal ("Local-Ready")** | **Google Gemini 3.5 Flash / Flash-Lite (`gemini-3.5-flash` Tier 1 / `gemini-3.5-flash-lite` Tier 2)** + **Ollama Local** (`LLM_BACKEND=local_ollama`) + **Mock** (CI) | Patrón Strategy (`VLMProviderInterface`) intercambiable por variable de entorno sin modificar el motor determinístico. |
| **Embeddings Visuales (768d)** | `EmbeddingProviderInterface` (`perceptual_768` cloud-safe + opción `siglip_local`) | Vectores normalizados de 768 dimensiones en `pgvector` HNSW. Evita OOM en contenedores free-tier de 512 MB RAM manteniendo detección real de duplicados/recortes. |
| **Pre-procesamiento Cliente** | **Pre-escalado y compresión WebP `1024x1024` en navegador** (Canvas API) | Incorporación directa de la devolución docente de Entrega 1 para evitar saturación de ancho de banda y reducir latencias de subida. |

---

## 2. Principios Innegociables de Arquitectura

1. **Frontera quirúrgica IA vs. Determinismo:** El VLM únicamente percibe y devuelve un JSON Pydantic cerrado (`VisionDamageAssessmentResponse`: pieza, severidad física, acción técnica, bounding box y preexistencia). **Tiene estrictamente prohibido manejar dinero, precios o sumas.** El 100% de horas de chapa, paños de pintura (Baremo CESVI), repuestos por VIN, franquicias y cláusula de Destrucción Total (80%) se calcula en Python con `Decimal` y PostgreSQL ACID.
2. **Barrera Forense a Costo USD 0:** El backend valida nitidez (`OpenCV` Laplaciano > 100), iluminación (> 30), MIME/tamaño, `SHA-256`, metadatos EXIF y ELA antes de consumir un solo token de IA. Las fotos inválidas retornan `HTTP 422`.
3. **Arquitectura "Local-Ready" real:** El adaptador de inferencia permite conmutar entre nube (`gemini`) y ejecución local (`local_ollama`) para validar el análisis de SLMs (20% de la rúbrica).
4. **Commits progresivos reales:** Construcción incremental en **9 fases y 46 sub-tareas atómicas (0.1 → 8.3, desdoblando 1.1 en 1.1a/1.1b, Fase 4 en 4.1a–4.3b, Fase 5 en 5.1a–5.5 y Fase 6 en 6.1–6.9 con 1 pantalla/funcionalidad por commit)** con commits pequeños y descriptivos en `PedroS2001/VisioPeritaje-IA` (requisito eliminatorio contra el "commit único").

---

## 3. Arquitectura Técnica de Ejecución

```mermaid
flowchart TD
    subgraph FRONT["Frontend SPA / PWA (React + Vite + TS + Tailwind)"]
        M1["Asistente Guiado de Captura<br/>• Silueta SVG alineada<br/>• Pre-escalado WebP 1024x1024 en cliente<br/>• Validación Edge preliminar"]
        M2["Consola del Perito Liquidador<br/>• Visor con Bounding Boxes SVG<br/>• Cotejo vs. Alta de Póliza<br/>• Auditoría CESVI vs. Taller<br/>• Sign-off Human-in-the-Loop"]
        M3["Dashboard FinOps / Antifraude<br/>• Tokens, USD, Tier 1/2<br/>• Alertas pgvector y SLA Art. 56"]
    end

    subgraph API["Backend FastAPI (Python + Pydantic v2 + SQLAlchemy Async)"]
        SEC["Seguridad OWASP<br/>• JWT + RBAC + RLS<br/>• Rate Limit (Redis)<br/>• Sanitizador Prompt Injection"]
        ING["Pipeline Forense (Costo USD 0)<br/>• OpenCV Laplaciano > 100<br/>• ExifRead + SHA-256 + ELA<br/>• Normalización WebP 1024x1024"]
        ORQ["Orquestador IA Local-Ready<br/>• Strategy VLMProviderInterface<br/>• Tenacity Backoff + Jitter<br/>• Circuit Breaker + DLQ"]
        DET["Motor Determinístico ACID<br/>• Baremo CESVI (horas/paños)<br/>• Repuestos OEM por VIN<br/>• Franquicia + DT 80% + SLA 30d"]
    end

    subgraph AI["Proveedores IA Intercambiables"]
        GEM["Gemini 3.5 Flash / Flash-Lite<br/>(gemini-3.5-flash · gemini-3.5-flash-lite · Structured Outputs JSON)"]
        OLL["Ollama Local (SLM/VLM)<br/>(Qwen2.5-VL / Gemma3 / Llama3.2)"]
        EMB["Embedding Visual 768d<br/>(SigLIP / Adaptador Cloud-Safe)"]
    end

    subgraph DATA["Persistencia Híbrida y Storage"]
        PG["PostgreSQL 16 + pgvector<br/>• Tablas ACID + RLS<br/>• Índice HNSW Coseno >= 0.88"]
        RED["Redis 7<br/>• Jobs / Rate Limit / Circuit Breaker"]
        OBJ["Object Storage (MinIO / S3 / Supabase)<br/>• Original inmutable + WebP 1024"]
    end

    M1 -->|"Upload comprimido WebP"| SEC
    M2 <-->|"REST + JSON Tipado"| SEC
    M3 --> SEC
    SEC --> ING
    ING -->|"HTTP 422 si borrosa"| M1
    ING --> OBJ
    ING --> RED
    RED --> ORQ
    ORQ --> GEM
    ORQ -.->|"LLM_BACKEND=local_ollama"| OLL
    ORQ --> EMB
    EMB -->|"Similitud Coseno"| PG
    ORQ -->|"JSON Físico sin montos"| DET
    DET <-->|"Transacción ACID"| PG
```

---

## 4. Estructura Objetivo del Monorepo

```text
VisioPeritaje-IA/
├── .agents/
│   ├── skills/                           # 7 skills nativas Antigravity (visio-*)
│   └── subagents/                        # Perfiles red-team-auditor y edge-test-engineer
├── .github/workflows/ci.yml              # Ruff + Pytest + Vite build en cada push
├── .gitignore                            # Blindado contra .env, venv, node_modules, binarios
├── .env.example                          # Plantilla completa sin credenciales reales
├── AGENTS.md                             # Reglas globales siempre activas (frontera IA/Decimal, OWASP, Git)
├── docker-compose.yml                    # Postgres 16 (pgvector), Redis 7, MinIO, Backend, Frontend
├── README.md                             # Arquitectura, arranque rápido, Swagger y URLs en vivo
├── docs/
│   ├── Expediente_Completo_VisioPeritaje_IA.md
│   ├── devolucion_profesor.txt
│   ├── PLAN_FASE_2.md
│   ├── skills/                           # README.md índice académico de trazabilidad Co-Work
│   ├── bitacora_cowork_fase2.md          # Registro vivo de iteraciones y fallos corregidos
│   └── evidencia_entrega_2/              # Logs HTTP 200, capturas, Nielsen, OWASP y Ollama
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── alembic/versions/                 # Migraciones versionadas (pgvector HNSW + RLS)
│   ├── app/
│   │   ├── main.py                       # FastAPI, middlewares, headers OWASP, error handler
│   │   ├── core/                         # config.py, database.py, security.py, rate_limit.py, logging.py
│   │   ├── models/                       # ORM SQLAlchemy 2 (10+ tablas ACID + Vector(768))
│   │   ├── schemas/                      # Contratos Pydantic v2 (VisionDamageAssessmentResponse, etc.)
│   │   ├── services/
│   │   │   ├── forensics.py              # OpenCV Laplaciano, EXIF, SHA-256, ELA, WebP 1024, blur PII
│   │   │   ├── storage.py                # StorageAdapter (MinIO / S3 / Supabase / Local)
│   │   │   ├── embeddings.py             # EmbeddingProviderInterface + query HNSW pgvector
│   │   │   ├── settlement_engine.py      # Motor determinístico CESVI, VIN, Franquicia, DT 80%, SLA
│   │   │   └── vlm/                      # base.py, gemini_provider.py, ollama_provider.py, mock_provider.py, sanitizer.py, orchestrator.py
│   │   ├── api/v1/                       # router.py, auth.py, claims.py, settlement.py, analytics.py
│   │   └── seeds/seed_data.py            # Baremo CESVI, repuestos VIN y 4 siniestros demo
│   └── tests/                            # Forensics, Settlement, pgvector, Resilience, OWASP
├── frontend/
│   ├── Dockerfile
│   ├── package.json
│   ├── vite.config.ts
│   ├── index.html
│   └── src/
│       ├── main.tsx
│       ├── App.tsx
│       ├── api/client.ts                 # Fetch tipado con AbortController (cancelación UX)
│       ├── types/domain.ts               # Tipos TS espejados de Pydantic OpenAPI
│       ├── utils/imageCompressor.ts      # Compresión WebP 1024x1024 + chequeo nitidez en cliente
│       ├── components/                   # AppShell, GuidedCamera, DamageCanvas, OnboardingCompare, CesviAuditPanel, ErrorAlert
│       └── pages/                        # LoginPage, ClaimsListPage, MobileCapturePage, AdjusterConsolePage, FinOpsDashboardPage
└── scripts/
    ├── benchmark_local_ollama.py         # Benchmark comparativo Ollama local vs. Gemini Cloud
    └── security_audit_check.py           # Verificación automatizada de controles OWASP
```

---

## 5. Hoja de Ruta Detallada (9 Fases · 46 Sub-tareas)

### Fase 0 · Esqueleto del Proyecto, Infraestructura Local y Skills Co-Work

- [x] **0.1 · Docker, Infraestructura Base y Skills Co-Work**
  - **Entregables:** *(Ya preparados)* `AGENTS.md`, `.agents/skills/` (6 skills de dominio), `.agents/subagents/` (2 perfiles), `docs/skills/README.md` y `docs/bitacora_cowork_fase2.md`; *(Pendiente)* `docker-compose.yml` (`pgvector/pgvector:pg16` con healthcheck, `redis:7-alpine`, `minio/minio` con buckets `evidence-raw` y `evidence-webp`, `backend` y `frontend`), `.env.example` y `.gitignore` auditado.
  - **Verificación:** `docker compose up -d postgres redis minio` con los 3 servicios en estado `healthy`.
  - **Commit:** `chore(infra): docker-compose con pgvector/redis/minio y env.example`

- [x] **0.2 · Esqueleto Backend (FastAPI)**
  - **Entregables:** `backend/pyproject.toml`, `backend/Dockerfile` (`python:3.12-slim`), `backend/app/main.py`, `core/config.py` (Pydantic Settings 12-Factor), `core/logging.py` (logs JSON con `request_id` y `latency_ms`), `GET /v1/health` chequeando conectividad real a Postgres+`pgvector` y Redis, Swagger `/docs` y test inicial.
  - **Verificación:** `GET /v1/health` → `HTTP 200` (`postgres_pgvector: true`, `redis: true`) y `pytest` verde.
  - **Commit:** `feat(backend): esqueleto FastAPI con config 12-factor, logs JSON y healthcheck`

- [x] **0.3 · Esqueleto Frontend (React + Vite) y CI**
  - **Entregables:** `frontend/` (React + TypeScript + Vite + Tailwind CSS) con shell enterprise dark fiel a los wireframes (`#0b1120`, `#111827`), `src/api/client.ts` consultando `/v1/health` en vivo, y `.github/workflows/ci.yml` (`ruff`, `pytest`, `npm run build`).
  - **Verificación:** `npm run build` sin errores y badge verde de conexión al API en pantalla.
  - **Commit:** `feat(frontend): esqueleto React+Vite+Tailwind conectado a API y pipeline CI`

---

### Fase 1 · Persistencia Híbrida ACID + `pgvector`, Auth y Dataset Seed

- [x] **1.1a · Base Async Multi-Tenant y Modelos ORM ACID (`SQLAlchemy 2` + `pgvector`)**
  - **Entregables:** `backend/pyproject.toml` (`pgvector`, `alembic`), `core/database.py` (engine/sesión async, `Base` con naming convention y `set_tenant_context`/`tenant_session` vía `set_config('app.tenant_id', ..., true)`) y paquete `app/models/` con las 15 entidades ACID (`Tenant`, `User`, `Poliza`, `Vehiculo`, `FotoInspeccionPrevia`, `Siniestro`, `FotoSiniestro` con `Vector(768)`, `PresupuestoTaller`, `ItemPresupuestoTaller`, `DictamenPericialIA`, `DeteccionPiezaIA`, `BaremoCesvi`, `CatalogoRepuestosVin`, `LiquidacionOficial`, `AuditLog`) usando `NUMERIC(14,2)` para todo importe y cero campos monetarios en tablas de dictamen IA.
  - **Verificación:** `ruff check app tests` limpio y `pytest -v` (`14 passed`) validando contrato ORM, frontera IA/determinismo y aislamiento de GUC `app.tenant_id` en PostgreSQL 16 real.
  - **Commit:** `feat(db): engine async multi-tenant y modelos ORM ACID SQLAlchemy 2`

- [x] **1.1b · Migración Alembic (`0001_initial_schema`), `pgvector` HNSW y Políticas RLS**
  - **Entregables:** `backend/alembic.ini`, `backend/alembic/env.py` en modo async y migración `backend/alembic/versions/0001_initial_schema.py` creando extensión `vector`, las 15 tablas ACID, índice HNSW sobre `fotos_siniestro.embedding_siglip_768` (`vector_cosine_ops`, `m=16, ef_construction=64`) y políticas RLS (`ENABLE` + `FORCE ROW LEVEL SECURITY`) por `tenant_id` con verificación en rol no-superuser.
  - **Verificación:** `alembic upgrade head`, `alembic downgrade base` + `alembic upgrade head`, inspección del índice HNSW en `pg_indexes` y test de aislamiento RLS real entre 2 tenants.
  - **Commit:** `feat(db): migracion Alembic inicial con pgvector HNSW y politicas RLS`

- [x] **1.2 · Autenticación JWT y RBAC Multi-Tenant**
  - **Entregables:** `core/security.py` y `api/v1/auth.py` (`POST /v1/auth/login`, `GET /v1/auth/me`) con hashing seguro y roles (`TALLER`, `PERITO_AUDITOR`, `GERENTE_ANTIFRAUDE`), más dependencias de autorización e inyección automática de `tenant_id` en sesión SQL.
  - **Verificación:** Login devuelve JWT válido; rutas protegidas rechazan con `401/403` según rol.
  - **Commit:** `feat(auth): autenticacion JWT, RBAC por rol y contexto multi-tenant RLS`

- [x] **1.3 · Dataset Seed Realista (CESVI, VIN y 4 Casos Demo)**
  - **Entregables:** `backend/app/seeds/seed_data.py` idempotente: 3 usuarios demo (`perito@visioperitaje.ar`, `taller@redhomologada.ar`, `fraude@visioperitaje.ar`), 48 reglas de **Baremo CESVI** (12 piezas × 4 severidades), catálogo OEM por VIN (Peugeot 208 Feline 2023, Fiat Cronos 2022, Renault Kangoo 2024 y Volkswagen Gol Trend 2021 — actualizado con fotos reales en Iter. #43) y **4 siniestros precargados**:
    1. `#2026-088412` — Peugeot 208 (`AF-324-KP`): réplica del Wireframe 2 (Presupuesto `\$1.420.000` vs. CESVI `\$340.000`, franquicia `\$120.000`, neto `\$220.000`).
    2. `#2026-088415` — Fiat Cronos (`AG-112-TR`): caso de Destrucción Total ≥ 80% (`EXC-07`).
    3. `#2026-088419` — Renault Kangoo (`AF-901-MM`): caso con daño preexistente en fotos de alta de póliza.
    4. `#2026-088422` — Volkswagen Gol Trend (`AE-550-ZX`): caso con alerta de fraude `pgvector` (`>= 0.88`, `EXC-03`).
  - **Verificación:** Ejecutar el seed 2 veces sin duplicados y listar los 4 casos por API.
  - **Commit:** `feat(seed): baremo CESVI, catalogo repuestos VIN y 4 escenarios demo`

---

### Fase 2 · Ingesta Forense y Pre-procesamiento Determinístico (Costo USD 0)

- [x] **2.1 · Adaptador de Almacenamiento (`StorageAdapter`)**
  - **Entregables:** `backend/app/services/storage.py` con soporte MinIO/S3 (`boto3`) y fallback a filesystem local para tests, separando `evidence-raw/` (original inmutable) y `evidence-webp/` (`1024x1024`).
  - **Verificación:** Test de escritura/lectura en MinIO y recuperación de bytes idénticos.
  - **Commit:** `feat(storage): adaptador S3/MinIO para evidencia inmutable y WebP`

- [x] **2.2 · Pipeline Forense CPU (`forensics.py`)**
  - **Entregables:** `backend/app/services/forensics.py`: validación MIME/magic bytes y límite 15 MB, hash `SHA-256` + timestamp UTC servidor, filtro Laplaciano OpenCV (`> 100`), brillo medio (`> 30`), extracción EXIF fecha/GPS (`EXC-02` → `alerta_exif`), análisis **ELA** (*Error Level Analysis*), difuminado de rostros (Haar Cascade OpenCV, Ley 25.326) y normalización `1024x1024` WebP (calidad 85, letterbox).
  - **Verificación:** `pytest tests/test_forensics.py` (foto borrosa/oscura falla a costo USD 0; foto 4K nítida normaliza a WebP `< 450 KB`).
  - **Commit:** `feat(forensics): filtro Laplaciano OpenCV, EXIF, ELA, SHA-256 y WebP 1024x1024`

- [x] **2.3 · Endpoints de Siniestros e Ingesta (`upload-pack`)**
  - **Entregables:** `backend/app/api/v1/claims.py`: `GET/POST /v1/claims`, `GET /v1/claims/{claim_id}`, `POST /v1/claims/{claim_id}/evidence/upload-pack` (`HTTP 422` si borrosa / `HTTP 202` si válida) y `GET /v1/claims/{claim_id}/evidence/{foto_id}/image`.
  - **Verificación:** Prueba en Swagger/pytest subiendo foto borrosa (`422` en `< 50 ms`) y foto válida (`202`).
  - **Commit:** `feat(api): endpoints de siniestros e ingesta forense upload-pack`

---

### Fase 3 · Plano de IA "Local-Ready" y Antifraude `pgvector`

- [x] **3.1 · Contrato Pydantic Estricto y Sanitizador LLM01**
  - **Entregables:** `backend/app/schemas/vision.py` (`VisionDamageAssessmentResponse` con enums cerrados `PieceCode`, `PhysicalSeverity`, `TechnicalAction`, bounding box normalizado y **cero campos monetarios**) + `backend/app/services/vlm/sanitizer.py` encapsulando texto no confiable en `<untrusted_document_text>`.
  - **Verificación:** Tests unitarios validando rechazo de campos inválidos y neutralización de intentos de prompt injection.
  - **Commit:** `feat(ai): contrato Pydantic sin montos y sanitizador OWASP LLM01`

- [x] **3.2 · Adaptadores VLM (`Strategy` Cloud / Local / Mock)**
  - **Entregables:** `backend/app/services/vlm/base.py` (`VLMProviderInterface`), `gemini_provider.py` (`gemini-3.5-flash` en Tier 1 y `gemini-3.5-flash-lite` en Tier 2, parametrizable vía `GEMINI_MODEL_TIER1` / `GEMINI_MODEL_TIER2`, con Structured Outputs + conteo de tokens/USD), `ollama_provider.py` (`LLM_BACKEND=local_ollama` vía `httpx` contra `/api/chat`) y `mock_provider.py` para CI/tests.
  - **Verificación:** Conmutación de proveedor vía `LLM_BACKEND` sin tocar lógica de negocio.
  - **Commit:** `feat(ai): proveedores VLM intercambiables Gemini, Ollama local y Mock`

- [x] **3.3 · Embeddings 768d y Detección de Fraude `pgvector`**
  - **Entregables:** `backend/app/services/embeddings.py` (`perceptual_768` cloud-safe + opción `siglip_local`) y consulta SQL HNSW en `pgvector` detectando fotos recicladas/recortadas (`cosine_similarity >= 0.88` → `flag_sospecha_fraude = True`, `EXC-03` + `twin_claim_id`).
  - **Verificación:** `pytest tests/test_pgvector_fraud.py` detectando foto recortada un 5% con brillo alterado (`>= 0.88`).
  - **Commit:** `feat(antifraud): embeddings visuales 768d y busqueda HNSW en pgvector`

- [x] **3.4 · Orquestador Resiliente (`analyze-damage`) y Circuit Breaker**
  - **Entregables:** `backend/app/services/vlm/orchestrator.py` (ruteo Tier 1/2, tope `USD 0.025`/siniestro y techo diario en Redis, `tenacity` Exponential Backoff + Full Jitter, Circuit Breaker en Redis con 5 fallos → DLQ `dlq:vlm_failed` + derivación manual), endpoint `POST /v1/claims/{claim_id}/analyze-damage` y `tests/test_vlm_resilience.py`.
  - **Verificación:** Tests simulando `HTTP 429`, 5 fallos consecutivos (Circuit Breaker abierto → DLQ) y log real `HTTP 200` con latencia y tokens.
  - **Commit:** `feat(ai): orquestador VLM con backoff, circuit breaker Redis y endpoint analyze-damage`

---

### Fase 4 · Motor Determinístico de Liquidación (Baremo CESVI, VIN, Franquicia y DT 80%)

- [x] **4.1a · Esquemas Financieros Pydantic y Motor Puro `Decimal`**
  - **Entregables:** `backend/app/schemas/settlement.py` (`SlaSemaphoreStatus`, `SignOffDecision`, `SlaArt56StatusResponse`, `SettlementAuditLineItem`, `SettlementCalculateRequest`, `SettlementAdjustRequest`, `SettlementSignOffRequest`, `SettlementResponse` con `extra="forbid"`, cuantización `ROUND_HALF_UP` y rechazo `Infinity`/`NaN`) y capa pura en `backend/app/services/settlement_engine.py` (cero `float`, cruce CESVI/VIN, exclusión preexistencias/piezas intactas, franquicia fija/porcentual con piso `0.00`, DT `>= 80.00%`, semáforo SLA Art. 56 Ley 17.418 y payload ERP con `sha256_integrity`).
  - **Verificación:** Cero `\bfloat\b`, `ruff check` limpio y cálculo exacto sobre `#2026-088412` (`$340.000,00` baremo, `$220.000,00` neto, `$1.080.000,00` ahorro).
  - **Commit:** `feat(settlement): esquemas financieros y motor puro Decimal CESVI/VIN/franquicia/DT 80%`

- [x] **4.1b · Servicio ACID de Persistencia, Ajuste Auditado y Sign-off ERP**
  - **Entregables:** Funciones ACID en `backend/app/services/settlement_engine.py` (`calculate_and_persist_settlement`, `adjust_settlement_with_audit`, `sign_off_settlement_with_erp`) con bloqueo `SELECT ... FOR UPDATE`, trazabilidad inmutable en `audit_logs`, bloqueo antifraude `EXC-03` (solo `GERENTE_ANTIFRAUDE` puede rechazar) y regla `EXC-07` (`CONFIRMAR_DESTRUCCION_TOTAL`), más exportaciones en `services/__init__.py` y handler global `SettlementError` en `main.py`.
  - **Verificación:** `ruff check` limpio, `pytest` (`119 passed`) y verificación ACID contra los 4 siniestros demo en PostgreSQL.
  - **Commit:** `feat(settlement): servicio ACID de liquidacion, ajuste auditado y sign-off ERP`

- [x] **4.2a · Endpoints de Liquidación y Sign-off Human-in-the-Loop**
  - **Entregables:** `backend/app/api/v1/settlement.py` (`POST /v1/claims/{id}/settlement/calculate`, `PATCH /v1/claims/{id}/settlement/adjust`, `POST /v1/claims/{id}/sign-off`) con RBAC `PERITO_AUDITOR`/`GERENTE_ANTIFRAUDE` y registro en `router.py`, más evidencia real `HTTP 200` en `docs/evidencia_entrega_2/phase4_settlement_calculate_http200.json` y `phase4_signoff_erp_http200.json`.
  - **Verificación:** `ruff check` limpio, `/openapi.json` actualizado y flujo completo en vivo `calculate → adjust → sign-off → AuditLog`.
  - **Commit:** `feat(api): endpoints de liquidacion deterministica, ajuste auditado y sign-off ERP`

- [x] **4.2b · Endpoint de Analítica FinOps, SLA Art. 56 y Antifraude**
  - **Entregables:** `backend/app/schemas/analytics.py` (`FinOpsAnalyticsResponse`, `TierUsageBreakdown`, `SlaUrgentClaimItem`) y `backend/app/api/v1/analytics.py` (`GET /v1/analytics/finops`) con agregaciones SQL en `Decimal`, tokenomics por tier, ahorros CESVI, alertas fraude/EXIF, estado Circuit Breaker/DLQ filtrado por `tenant_id` con fallback Redis offline y semáforo SLA Art. 56, más evidencia `docs/evidencia_entrega_2/phase4_analytics_finops_http200.json`.
  - **Verificación:** `GET /v1/analytics/finops` → `HTTP 200` (perito/gerente), `403` (`TALLER`), `401` (anónimo).
  - **Commit:** `feat(analytics): endpoint FinOps con tokenomics, ahorros CESVI, antifraude y SLA Art 56`

- [x] **4.3a · Suite Unitaria Exhaustiva del Motor Determinístico al Centavo**
  - **Entregables:** `backend/tests/test_settlement_engine.py` validando AST/regex cero `float`, caso `#2026-088412` exacto, borde `79.99%`/`79.995%`/`80.00%`/`89.85%`, modalidades de franquicia y piso `$0.00`, preexistencias (`#2026-088419`), umbral `pgvector` `0.8799` vs. `0.8800`, anti-duplicación de ítems/piezas omitidas, fronteras SLA Art. 56, bloqueo de ajustes sobre piezas excluidas/intactas, rechazo `Infinity`/`NaN` y hash `sha256_integrity` ERP.
  - **Verificación:** `ruff check` limpio y `pytest tests/test_settlement_engine.py -v` 100% verde.
  - **Commit:** `test(settlement): suite unitaria al centavo de baremo CESVI, franquicia, DT 80% y SLA`

- [x] **4.3b · Suite de Integración API/AuditLog/RLS/FinOps y Hardening Red Team**
  - **Entregables:** `backend/tests/test_settlement_api.py` (flujo E2E con `AuditLog`, concurrencia `SELECT ... FOR UPDATE`, doble sign-off `409`, `EXC-03`/`EXC-07`, RBAC `TALLER` `403`, RLS `NOSUPERUSER NOBYPASSRLS`, hidratación de liquidaciones seedeadas, `HTTP 422` ante `Infinity`, aislamiento DLQ cross-tenant y fallback Redis offline) + auditoría `red-team-auditor` y commit `fix(settlement): hardening post-auditoria Red Team de Fase 4`.
  - **Verificación:** `ruff check app tests alembic` limpio, `pytest -v` (`135 passed`) y `GET /v1/health` → `HTTP 200`.
  - **Commit:** `test(api): integracion de liquidacion, ajustes AuditLog, sign-off ERP y FinOps` (+ `fix(settlement)` y `docs(plan)`)

---

### Fase 5 · Frontend Web y Asistente Móvil (Wireframes 1 y 2 + Heurísticas de Nielsen)

- [x] **5.1a · Contratos TS Espejados, Cliente API JWT, `AuthContext`, `ErrorAlert` y `AppShell` Navegable**
  - **Entregables:** `frontend/src/index.css` (`<dialog:modal>` + `.table-wrapper` `@container`), `src/types/domain.ts` (contratos Pydantic v2 con `Decimal` como `string`, mapas en español asegurador y detección de hashes sintéticos), `src/api/client.ts` (Bearer JWT, `AbortController`, `FormData`, `Blob`), `src/context/AuthContext.tsx`, `src/components/ErrorAlert.tsx` (Nielsen #2 y #9) y `src/components/AppShell.tsx` con navegación desktop/móvil RBAC.
  - **Verificación:** `npm run typecheck && npm run build` verde.
  - **Commit:** `feat(ui): contratos TS espejados, cliente API JWT, AuthContext y ErrorAlert Nielsen`

- [x] **5.1b · Pantalla de Login JWT con Accesos Rápidos Demo (`LoginPage`)**
  - **Entregables:** `frontend/src/pages/LoginPage.tsx` (formulario accesible `autocomplete="username"` / `current-password"`, toggle contraseña, cancelación `AbortController` y 3 tarjetas de acceso rápido 1-clic por rol) y extracción de `SystemHealthPage.tsx`.
  - **Verificación:** `npm run typecheck && npm run build` verde y login real contra `POST /v1/auth/login`.
  - **Commit:** `feat(ui): pantalla LoginPage JWT con accesos rapidos demo por rol`

- [x] **5.1c · Bandeja Principal de Siniestros con Semáforo SLA Art. 56 y Filtros (`ClaimsListPage`)**
  - **Entregables:** `frontend/src/pages/ClaimsListPage.tsx` con 4 KPIs, búsqueda en vivo, filtros por estado/alertas, tabla responsiva accesible y semáforo SLA Art. 56 (`VERDE`/`AMARILLO`/`ROJO`/`VENCIDO`).
  - **Verificación:** Listado real de los 4 casos demo desde `GET /v1/claims` y filtrado en vivo.
  - **Commit:** `feat(ui): bandeja principal de siniestros con semaforo SLA Art 56 y filtros`

- [x] **5.2a · Compresor WebP `1024x1024` y Pre-validación Óptica Edge en Cliente (`imageCompressor.ts`)**
  - **Entregables:** `frontend/src/utils/imageCompressor.ts` (Canvas API `1024×1024` WebP calidad `0.85` con letterbox, cálculo en cliente de varianza Laplaciana `> 100` y brillo `> 30` Nielsen #5, y generadores demo nítida/borrosa).
  - **Verificación:** `npm run typecheck && npm run build` verde y reducción `2.09 MB → 30.9 KB` (`-99%`) en navegador.
  - **Commit:** `feat(ui): compresor WebP 1024x1024 en cliente y prevalidacion optica edge`

- [x] **5.2b · Componente `GuidedCamera` con Silueta Guía SVG en 5 Pasos (Wireframe 1)**
  - **Entregables:** `frontend/src/components/GuidedCamera.tsx` fiel a Wireframe 1 con siluetas SVG diferenciadas en 5 pasos, telemetría de luz/distancia/nitidez, tarjeta `VALIDACIÓN EDGE EN DISPOSITIVO` y botón cámara/reemplazo (Nielsen #3 y #5).
  - **Verificación:** Bloqueo local ante foto borrosa (`Lapl. 0.4`) y aprobación con foto nítida (`Lapl. 882.7`).
  - **Commit:** `feat(ui): componente GuidedCamera con silueta SVG en 5 pasos y validacion edge`

- [x] **5.2c · Pantalla `MobileCapturePage` (Alta, Presupuesto, `upload-pack` y `AbortController`)**
  - **Entregables:** `frontend/src/pages/MobileCapturePage.tsx` con asociación a siniestro existente o alta + presupuesto de taller (`POST /v1/claims`), stepper de 4 etapas (Nielsen #1), envío `upload-pack` (`HTTP 202`), cancelación `AbortController` (Nielsen #3) y análisis VLM.
  - **Verificación:** `npm run typecheck && npm run build` verde y flujo integrado en `App.tsx`.
  - **Commit:** `feat(ui): pantalla MobileCapturePage con presupuesto, upload-pack y cancelacion AbortController`

- [x] **5.3a · Visor `DamageCanvas` con Bounding Boxes SVG Interactivos sobre WebP `1024x1024`**
  - **Entregables:** `frontend/src/components/DamageCanvas.tsx` con descarga autenticada por `Blob` (y esquema técnico SVG 1:1 para hashes sintéticos seedeados evitando 404 en consola), Bounding Boxes SVG interactivos sincronizados y lista de detecciones físicas sin montos.
  - **Verificación:** `npm run typecheck && npm run build` verde y cero errores 404 en navegador.
  - **Commit:** `feat(ui): visor DamageCanvas con Bounding Boxes SVG interactivos sobre WebP 1024x1024`

- [x] **5.3b · Panel `OnboardingCompare` (Alta de Póliza vs. Siniestro + Similitud `pgvector`)**
  - **Entregables:** `frontend/src/components/OnboardingCompare.tsx` con comparativa lado a lado de inspección previa, alertas `EXC-02` (EXIF) / `EXC-06` (fosa mecánica) y barra de similitud `pgvector` (umbral `0.88`, salto a expediente gemelo `EXC-03`).
  - **Verificación:** Validación visual sobre `#2026-088412` (`0.04` inédita) y `#2026-088422` (`0.96 >= 0.88` fraude).
  - **Commit:** `feat(ui): panel OnboardingCompare de alta de poliza y similitud antifraude pgvector`

- [x] **5.3c · Panel `CesviAuditPanel`, Modales `<dialog>` Nativos y Pantalla `AdjusterConsolePage` (Wireframe 2)**
  - **Entregables:** `frontend/src/components/CesviAuditPanel.tsx` (3 KPIs de sobreprecio, desglose pieza × pieza, liquidación homologada, barra DT `80%`, modales `<dialog>` nativos para ajuste manual auditado y sign-off ERP) y `frontend/src/pages/AdjusterConsolePage.tsx`.
  - **Verificación:** Recorrido 1:1 del caso `#2026-088412` (`$1.420.000` vs. `$340.000`, neto `$220.000`), `#2026-088415` (`89.85%` DT) y `#2026-088422` (bloqueo `EXC-03`).
  - **Commit:** `feat(ui): consola del perito Wireframe 2 con auditoria CESVI, ajuste manual y sign-off ERP`

- [x] **5.4 · Dashboard FinOps, Antifraude, SLA Art. 56 y Telemetría IA (`FinOpsDashboardPage`)**
  - **Entregables:** `frontend/src/pages/FinOpsDashboardPage.tsx` con proveedor VLM activo, Circuit Breaker + cola DLQ, presupuesto diario FinOps, ahorro CESVI (`$ 3.385.000` / `26.04%`), tabla por tier VLM, alertas `pgvector`/EXIF y semáforo SLA Art. 56.
  - **Verificación:** `npm run typecheck && npm run build` verde y consumo real de `GET /v1/analytics/finops`.
  - **Commit:** `feat(ui): dashboard FinOps, antifraude, SLA Art 56 y telemetria de proveedor IA`

- [x] **5.5 · Auditoría E2E Desktop/Móvil (`browser`), Pulido Responsive y Evidencia Nielsen**
  - **Entregables:** Reconstrucción `visio-frontend`, recorrido E2E completo en desktop (`1440×900`) y móvil (`390×844`) con `0` errores de consola/CORS y `0` desborde horizontal, pulido responsive (`fix(ui)`), 5 capturas en `docs/evidencia_entrega_2/phase5_*.png` y matriz `docs/evidencia_entrega_2/phase5_nielsen_audit.md`.
  - **Verificación:** Inspección visual de las 5 capturas, `npm run build` verde y suite backend `pytest` (`135 passed`).
  - **Commit:** `docs(fase5): evidencia E2E desktop/movil, auditoria Nielsen y actualizacion de plan`

---

### Fase 6 · Completitud Operativa del Flujo End-to-End (Pre-OWASP / Pre-Deploy)

- [x] **6.1 · Carga y Visor de Fotos de Inspección Previa (Alta de Póliza)**
  - **Entregables:** Endpoints `POST /v1/vehicles/{vehicle_id}/onboarding-photos` y `GET /v1/vehicles/{vehicle_id}/onboarding-photos/{photo_id}/image` (RBAC `PERITO_AUDITOR`, normalización WebP vía `StorageAdapter`, persistencia en `FotoInspeccionPrevia` con RLS `tenant_id`) + carga guiada de fotos previas en `VehicleCreateModal.tsx` / `VehiclesPage.tsx` reflejada automáticamente en `OnboardingCompare.tsx`.
  - **Verificación:** Dar de alta un vehículo nuevo con fotos de inspección previa y comprobarlas lado a lado en `OnboardingCompare`; `pytest` y `npm run build` verdes.
  - **Commit:** `feat(vehicles): carga y visor de fotos de inspeccion previa en alta de poliza`

- [x] **6.2 · Absolución Auditada de Falsos Positivos Antifraude (`EXC-03`)**
  - **Entregables:** Acción exclusiva de `GERENTE_ANTIFRAUDE` (endpoint `POST /v1/claims/{claim_id}/fraud/clear` o decisión auditada en `settlement_engine.py` con justificación obligatoria) que desbloquea un falso positivo `EXC-03` conservando la evidencia histórica `pgvector` y registrando traza inmutable en `AuditLog` + modal `<dialog>` nativo de absolución en `CesviAuditPanel.tsx` / `OnboardingCompare.tsx`.
  - **Verificación:** `pytest` validando `403` para `PERITO_AUDITOR`/`TALLER`, desbloqueo efectivo por `GERENTE_ANTIFRAUDE` con `AuditLog` y posterior liquidación/sign-off exitoso.
  - **Commit:** `feat(antifraud): absolucion auditada de falsos positivos EXC-03 por gerente antifraude`

- [x] **6.3 · Timeline Visual de Auditoría (`AuditLog`) en Consola del Perito**
  - **Entregables:** Endpoint `GET /v1/claims/{claim_id}/audit-logs` (RBAC `PERITO_AUDITOR`/`GERENTE_ANTIFRAUDE`, aislamiento RLS) exponiendo historial cronológico de cálculos, ajustes manuales (diff JSON), absoluciones de fraude y sign-off ERP + pestaña/timeline de auditoría legal en `AdjusterConsolePage.tsx`.
  - **Verificación:** Recorrer `calculate → adjust → sign-off` y verificar la línea de tiempo completa en UI y tests de integración RBAC/RLS.
  - **Commit:** `feat(audit): endpoint y timeline visual de AuditLog en consola del perito`

- [x] **6.4 · Pulido RBAC en Navegación y Vistas por Rol (`AppShell` y Páginas)**
  - **Entregables:** Alineación 1:1 entre permisos del backend y visibilidad en UI (`AppShell.tsx`, `App.tsx`, `ClaimsListPage.tsx`, `VehiclesPage.tsx`, `AdjusterConsolePage.tsx`, `CesviAuditPanel.tsx`): `allowedRoles` explícito en sidebar/drawer móvil (ocultando `Nueva auditoría` para `GERENTE_ANTIFRAUDE` y `FinOps`/`Catálogos` para `TALLER`), guardas automáticas de vista en `App.tsx`, adaptación de la vista del `TALLER` a seguimiento sin botonera de liquidación ni alta de vehículos, y badges diferenciados por rol.
  - **Verificación:** `npm run typecheck && npm run build` verde y rebuild `visio-frontend`.
  - **Commit:** `feat(ui): adaptacion estricta de navegacion y controles por rol RBAC`

- [x] **6.5 · Ampliaciones de Presupuesto de Taller y Vista de Resolución**
  - **Entregables:** Endpoint `POST /v1/claims/{claim_id}/budgets` (RBAC `TALLER` propietario y `PERITO_AUDITOR`) para registrar presupuestos revisados o ampliaciones por daños descubiertos al desarmar (ligado a `EXC-06` fosa mecánica), versionado en `PresupuestoTaller`/`ItemPresupuestoTaller`, comparativa multi-versión en `CesviAuditPanel.tsx` y panel claro de estado/motivo de resolución visible para el `TALLER`.
  - **Verificación:** `tests/test_budget_supplements.py` validando `401/403/409`, aislamiento multi-tenant, alta de ampliación por `TALLER` propietario, `AuditLog` y recálculo CESVI `Decimal` (`155 passed`, `ruff check` y `npm run build` verdes).
  - **Commit:** `feat(claims): ampliaciones de presupuesto de taller y vista de resolucion`

- [x] **6.6 · Extracción OCR / Parseo Estructurado de Presupuestos (PDF / Foto)**
  - **Entregables:** Dependencia `pypdf` (`backend/pyproject.toml`), servicio Local-Ready `backend/app/services/budget_ocr.py` (`gemini` / `local_ollama` / `mock`, defensa OWASP LLM01 `<untrusted_document_text>`, enmascaramiento PII Ley 25.326 y `Decimal` estricto sin `float`), endpoint `POST /v1/claims/budgets/parse-document` (RBAC `TALLER`/`PERITO_AUDITOR`, `ParsedBudgetDraftResponse`), y botón *"Importar desde PDF/Foto"* en `MobileCapturePage.tsx` con tarjeta de confirmación humana antes de completar el formulario.
  - **Verificación:** `tests/test_budget_ocr.py` validando AST cero-`float`, neutralización de prompt injection, adaptadores Gemini/Ollama vía `MockTransport`, RBAC `401/403` y parseo PDF/imagen; `pytest` (`154 passed`), `ruff check` y `npm run build` verdes.
  - **Commit:** `feat(ocr): extraccion estructurada de presupuestos PDF/foto protegida contra LLM01`

- [x] **6.7 · Exportación PDF de Dictamen Pericial y Orden de Reparación**
  - **Entregables:** Dependencia `fpdf2` (`backend/pyproject.toml`), servicio determinístico cero-`float` `backend/app/services/pdf_export.py` (`DICTAMEN_PERICIAL` y `ORDEN_REPARACION` con `sha256_integrity` ERP y hash PDF), endpoint `GET /v1/claims/{claim_id}/settlement/export-pdf` (`backend/app/api/v1/settlement.py`), helper `downloadSettlementPdf` (`frontend/src/api/client.ts`) y botones por rol en `CesviAuditPanel.tsx`.
  - **Verificación:** `tests/test_settlement_pdf.py` validando AST cero-`float`, RBAC `401/403/404`, `%PDF-` y lectura real con `pypdf` verificando contenido y hash `sha256_integrity` (`157 passed`, `ruff check` y `npm run build` verdes).
  - **Commit:** `feat(settlement): exportacion PDF de dictamen pericial y orden de reparacion`

- [x] **6.8 · Inspección y Reprocesamiento de Cola DLQ (`dlq:vlm_failed`) desde FinOps**
  - **Entregables:** Esquemas `DlqIncidentItemResponse`, `DlqListResponse`, `DlqRetryResponse` (`backend/app/schemas/analytics.py`, cero punto flotante), endpoints `GET /v1/analytics/dlq` y `POST /v1/analytics/dlq/{claim_id}/retry` en `backend/app/api/v1/analytics.py` (RBAC `PERITO_AUDITOR`/`GERENTE_ANTIFRAUDE`, aislamiento estricto por `tenant_id`, recuperación de Circuit Breaker, limpieza selectiva de `dlq:vlm_failed` y `AuditLog(accion="DLQ_VLM_RETRY")`), más pestaña operativa `Cola DLQ` y acción `Reintentar` en `FinOpsDashboardPage.tsx`.
  - **Verificación:** `tests/test_dlq_analytics.py` validando `401/403`, aislamiento cross-tenant (`404` y conservación de entradas de otro tenant) y reproceso exitoso con `AuditLog` (`158 passed`, `ruff check` y `npm run build` verdes).
  - **Commit:** `feat(finops): inspeccion y reprocesamiento de cola DLQ vlm_failed desde UI`

- [x] **6.9 · ABM Administrativo de Baremo CESVI (con Importación Excel Oficial), Catálogo OEM por VIN y Usuarios**
  - **Entregables:** Endpoints CRUD multi-tenant en `/v1/admin` (`backend/app/api/v1/admin.py`, `schemas/admin.py`, `services/baremo_excel.py` con `openpyxl`) para gestionar reglas y tarifas masivas del **Baremo CESVI** en `Decimal`, **importar archivo Excel oficial (`.xlsx`) exclusivo para `GERENTE_ANTIFRAUDE` y descargar plantilla `.xlsx`**, administrar **Catálogo OEM por VIN**, y gestionar usuarios (`TALLER`, `PERITO_AUDITOR`, `GERENTE_ANTIFRAUDE`) con Argon2id y `AuditLog` + pantalla administrativa (`AdminCatalogPage.tsx`) con pestañas `Baremo CESVI`, `Repuestos OEM` y `Usuarios`.
  - **Verificación:** Subida de Excel oficial `.xlsx` (con rechazo `422` por fila/columna inválida y `403` para roles no autorizados), recálculo determinístico de siniestro al centavo en `Decimal`, alta/baja de usuario con bloqueo de login, `pytest` (`150 passed`), `ruff check` y `npm run build` verdes.
  - **Commit:** `feat(admin): ABM de baremo CESVI con carga Excel oficial, catalogo OEM por VIN y gestion de usuarios`

- [x] **6.10 · Ajuste de Matriz RBAC Operativa, Decisión Antifraude Binaria y Seguimiento Neutro para Taller**
  - **Entregables:**
    - Retirar `UserRole.TALLER` de `POST /v1/claims/{claim_id}/analyze-damage` (`backend/app/api/v1/claims.py`) y ocultar el botón *"Analizar IA"* para talleres en `AdjusterConsolePage.tsx` (exclusivo de `PERITO_AUDITOR` y `GERENTE_ANTIFRAUDE`).
    - Confidencialidad antifraude y seguimiento neutro para `TALLER`: mientras el expediente esté en auditoría o en `BLOQUEADO_ANTIFRAUDE`, el taller visualiza estado neutro (*"En revisión técnica"*) y solo su propia evidencia/presupuesto, sin exponer `flag_sospecha_fraude`, `twin_claim_id` ni desgloses internos de baremo hasta `LIQUIDADO_OFICIAL` (momento en que ve la liquidación aprobada y habilita la descarga de la Orden de Reparación PDF).
    - Capacidades operativas completas para `GERENTE_ANTIFRAUDE` (manteniendo el nombre/etiqueta actual del rol sin renombrarlo): habilitar creación de siniestros, carga de evidencia, OCR/carga de presupuestos y ampliaciones (`claims.py`, `AppShell.tsx`, `App.tsx`, `MobileCapturePage.tsx`) y alta de vehículos + fotos de inspección previa (`vehicles.py`, `VehiclesPage.tsx`), todo trazado en `AuditLog`.
    - Decisión antifraude binaria exclusiva de `GERENTE_ANTIFRAUDE`: incorporar `POST /v1/claims/{claim_id}/fraud/reject` (*Confirmar fraude y rechazar siniestro*) junto al existente `POST /v1/claims/{claim_id}/fraud/clear` (*Desestimar alerta y continuar*), exigiendo motivo obligatorio, transicionando atómicamente a `SiniestroEstado.RECHAZADO` / `LiquidacionEstado.RECHAZADA` con reserva e indemnización en `Decimal("0.00")`, registro inmutable en `AuditLog` (`accion="FRAUD_CONFIRMED_REJECTED"`), y modal `<dialog>` nativo de confirmación en `CesviAuditPanel.tsx` / `OnboardingCompare.tsx`.
  - **Verificación:** `pytest` (`160 passed`) validando `403` para `TALLER` en `analyze-damage`, ocultamiento de señales de fraude y baremo previo al cierre para `TALLER`, habilitación operativa completa de `GERENTE_ANTIFRAUDE`, flujo binario `fraud/clear` vs. `fraud/reject` en `Decimal("0.00")` con `AuditLog`, más `ruff check` (`All checks passed!`), `npm run typecheck`, `npm run build` y `GET /v1/health` (`200 OK`) verdes.
  - **Commit:** `feat(rbac): matriz operativa por rol, decision antifraude binaria y vista neutra de taller`

- [x] **6.11 · Atribución Visible de Taller en Auditorías y Selector Combobox de Talleres Disponibles**
  - **Entregables:**
    - Exponer `creado_por_nombre`, `creado_por_rol`, `taller_codigo` y `taller_origen_nombre` en `ClaimSummaryResponse` y `ClaimDetailResponse` (`backend/app/schemas/claim.py`, `backend/app/api/v1/claims.py`) con `selectinload(Siniestro.creado_por_user)`.
    - Nuevo endpoint `GET /v1/claims/workshops` (`WorkshopListResponse`, `WorkshopOptionResponse`) en `claims.py` devolviendo los talleres activos (`UserRole.TALLER`) del tenant autenticado sin exponer emails ni credenciales.
    - Mostrar badge de taller/origen en filas y búsqueda de `ClaimsListPage.tsx`, y en la barra contextual + selector de `AdjusterConsolePage.tsx` para `PERITO_AUDITOR` y `GERENTE_ANTIFRAUDE`.
    - Reemplazar entradas de texto libre de taller por selectores combobox (`<select>`) alimentados por `GET /v1/claims/workshops` en `MobileCapturePage.tsx` (presupuesto inicial), `CesviAuditPanel.tsx` (modal de ampliación de presupuesto y selector de taller asignado en sign-off ERP).
  - **Verificación:** `pytest` (`test_workshops_endpoint_and_claim_workshop_attribution` y `test_claims.py` verdes; `160 passed`, `1` fallo en `test_seed_is_idempotent_and_populates_expected_counts` por usuario manual `taller@taller.com` creado en BD local), `ruff check` (`All checks passed!`), `npm run typecheck`, `npm run build` y `GET /v1/health` (`200 OK`) verdes.
  - **Commit:** `feat(claims): atribucion visible de taller en auditorias y selector combobox de talleres`

---

### Fase 7 · Blindaje OWASP y Prueba de IA Local (`SLMs`)

- [x] **7.1 · Rate Limiting Redis, Headers HTTP y Privacidad PII**
  - **Entregables:** `backend/app/core/rate_limit.py` (OWASP API4 por IP y usuario autenticado con ventana fija atómica Lua en Redis y fallback acotado en memoria), configuración 12-Factor en `core/config.py`/`.env.example`, headers de seguridad HTTP (`nosniff`, `DENY`, `Referrer-Policy`, CSP, `Permissions-Policy`, `Cache-Control: no-store`, `Strict-Transport-Security` condicional) y error handler global sin fuga de stack traces en `main.py` (OWASP API3), más redacción ampliada de PII/credenciales en logs, campos estructurados y errores 422 (Ley 25.326), cuotas aplicadas en `auth.py`/`claims.py`/`analytics.py` y `backend/tests/test_rate_limit.py` + `backend/tests/conftest.py`.
  - **Verificación:** `ruff check app tests alembic` limpio, `pytest tests/test_rate_limit.py tests/test_health.py tests/test_vision_contract.py tests/test_auth.py -v` (`54 passed`), `pytest -q` (`168 passed`, 1 fallo conocido en `test_seed_is_idempotent_and_populates_expected_counts` por datos manuales en BD local) y verificación en vivo de `GET /v1/health` (`HTTP 200` + headers OWASP).
  - **Commit:** `feat(security): rate limiting Redis OWASP API4, headers HTTP y mascara PII`

- [x] **7.2 · Tests Automatizados y Script de Auditoría OWASP**
  - **Entregables:** `backend/tests/test_security_owasp.py` (14 pruebas dedicadas sobre `LLM01`, `API3`, `Privacidad Ley 25.326` y `API4`), `scripts/security_audit_check.py` (auditoría CLI en biblioteca estándar Python para higiene Git/cero secretos, análisis estático AST/OWASP y verificación HTTP en vivo con modo `--skip-live`) y evidencia de silicio en `docs/evidencia_entrega_2/phase7_owasp_audit.json` y `docs/evidencia_entrega_2/phase7_owasp_audit.md`.
  - **Verificación:** `ruff check app tests alembic` (`All checks passed!`), `pytest tests/test_security_owasp.py -v` (`14 passed in 4.10s`), `python scripts/security_audit_check.py --base-url http://127.0.0.1:8000` (`17/17 checks OK`), `--skip-live` (`13/13 checks OK`) y regresión completa `pytest -q` (`182 passed`, 1 fallo conocido en `test_seed_is_idempotent_and_populates_expected_counts` por datos manuales previos en BD local).
  - **Commit:** `test(security): suite OWASP LLM01/API3/API4 y auditoria de privacidad`

- [x] **7.3 · Benchmark Empírico con Ollama Local (`SLMs`)**
  - **Entregables:** Soporte opcional de Structured Outputs (`ollama_structured_outputs`) y ventana acotada (`ollama_num_ctx`) en `backend/app/services/vlm/ollama_provider.py` + `backend/app/core/config.py` + `.env.example`, test unitario en `backend/tests/test_vlm_providers.py`, script reproducible `scripts/benchmark_local_ollama.py` (evaluando en vivo `qwen2.5vl:7b` `Q4_K_M` en CPU vs. `gemini-3.5-flash` sobre `docs/images_test/208_1/izquierda.webp`, barrera forense USD 0, desacople determinístico CESVI en `Decimal` y OCR PDF con defensa LLM01), plan específico `docs/PLAN_ITERACION_7_3.md` y evidencias en `docs/evidencia_entrega_2/phase7_ollama_benchmark.{json,md}`.
  - **Verificación:** `ruff check` (`All checks passed!`), `pytest tests/test_vlm_providers.py tests/test_vlm_resilience.py tests/test_budget_ocr.py -v` (`42 passed`), `python scripts/security_audit_check.py --skip-live` (`13/13 checks OK`) y corrida real en vivo (`qwen2.5vl:7b` `format='json'` `FAILED` `33.105 ms` vs. Structured Outputs `OK` `80.665 ms`, `5.28 GiB` RAM, `3.0 tok/s`, `USD 0.000000` vs. `gemini-3.5-flash` `OK` `2.970 ms`, `USD 0.001469`).
  - **Commit:** `feat(local-ai): script de benchmark Ollama local vs Gemini cloud`

---

### Fase 8 · Despliegue en Producción y Evidencia de Entrega 2

- [x] **8.1 · Deploy Backend + Persistencia Cloud**
  - **Entregables:** `render.yaml`, `backend/start.sh`, provisión de PostgreSQL 17 + `pgvector` + Storage S3 en **Supabase** (`yjctrcxdobgnqocwrnms`, `us-east-1`, 16 tablas + índice HNSW + buckets privados `evidence-raw`/`evidence-webp` + `0` errores Security Advisor) y **Upstash Redis** (`rediss://`), deploy de FastAPI en **Render** (`https://visioperitaje-api.onrender.com`), ejecución de migraciones y seed en producción, más evidencia real en `docs/evidencia_entrega_2/phase8_prod_owasp_audit.json` y `docs/evidencia_entrega_2/phase8_prod_api_smoke_http200.json`.
  - **Verificación:** `GET https://visioperitaje-api.onrender.com/v1/health` → `200 OK` (`postgres_pgvector: true`, `redis: true`, `llm_backend: "gemini"`, HSTS), `/docs` → `200 OK`, `GET /v1/claims` (`4` casos seed) y `GET /v1/analytics/finops` → `200 OK`, `scripts/security_audit_check.py --base-url https://visioperitaje-api.onrender.com` (`17/17 checks OK`).
  - **Commit:** `chore(deploy): configuracion Render, Postgres pgvector cloud y Redis` (+ `docs(deploy)` verificación en vivo)

- [x] **8.2 · Deploy Frontend en Vercel y Verificación E2E en Vivo**
  - **Entregables:** `frontend/vercel.json`, deploy en **Vercel** (`https://visio-peritaje-ia.vercel.app`) apuntando a `https://visioperitaje-api.onrender.com`, validación E2E completa en navegador (desktop `1440×900` y móvil `390×844` sin desborde horizontal ni errores de consola/CORS) + flujo real completo en producción guardado en `docs/evidencia_entrega_2/phase8_prod_e2e_vlm_settlement_http200.json` y 5 capturas `docs/evidencia_entrega_2/phase8_prod_*.png`.
  - **Verificación:** Navegador E2E en vivo (`0` errores consola, `0` CORS, `0` HTTP `>= 400`; compresión WebP cliente `2.09 MB → 30.9 KB (-99%)` y bloqueo local de foto borrosa) + prueba API real en producción (`HTTP 422 EXC_01_OPTICAL_QUALITY`, subida `HTTP 202` a Supabase S3, `gemini-3.5-flash` en `2726 ms` / `2518` tokens / `USD 0.001316`, baremo CESVI `ARS 190.000,00` / neto `ARS 70.000,00` y `sign-off` ERP `LIQUIDADO_OFICIAL` con `sha256_integrity`).
  - **Commit:** `chore(deploy): configuracion Vercel y validacion E2E en produccion`

- [x] **8.3 · README Final y Paquete de Evidencias de Silicio**
  - **Entregables:** Actualización integral de `README.md` (tabla obligatoria de acceso directo en vivo Vercel/Render/Swagger/GitHub, credenciales demo RBAC, 4 siniestros precargados, diagrama Mermaid, stack justificado, arranque local Docker Compose + modo `local_ollama`, y comandos de verificación) + índice maestro `docs/evidencia_entrega_2/README.md` mapeado 1:1 a las Secciones 1–8 de `docs/Entrega_2_N2.docx` consolidando `10` capturas desktop/móvil, `6` trazas JSON `HTTP 200` (`ms`/tokens/USD), auditoría Nielsen, auditoría OWASP, benchmark Ollama local vs. Gemini y bitácora Co-Work (`#1` → `#42`).
  - **Verificación:** `python scripts/security_audit_check.py --base-url https://visioperitaje-api.onrender.com --timeout 60` (`17/17 checks OK`), `https://visio-peritaje-ia.vercel.app` (`HTTP 200`), verificación de integridad de los `23` archivos en `docs/evidencia_entrega_2/` (`MISSING: []`) y `git log --oneline` con historial progresivo limpio (`> 80` commits atómicos).
  - **Commit:** `docs(entrega2): README final y evidencias de silicio para informe PDF`

---

## 6. Matriz de Alineación con la Rúbrica de Entrega 2

| Criterio Evaluado | Peso | Evidencia Verificable en este Plan |
| :--- | :---: | :--- |
| **App Funcionando y Enlaces Verificables** | 30% | URLs en vivo (Vercel + Render + Postgres `pgvector`), Swagger `/docs` y ≥ 26 commits progresivos en GitHub. |
| **Arquitectura y Stack Técnico Justificado** | 20% | Separación quirúrgica IA vs. Baremo CESVI ACID, patrón Strategy Local-Ready, compresión WebP en cliente + filtro Laplaciano backend. |
| **Evaluación UX/UI (Nielsen + Usuarios)** | 20% | Wireframes 1 y 2 implementados con las 5 heurísticas verificables (#1, #2, #3, #5, #9) y prueba real. |
| **Reflexión Crítica IA Local (SLMs)** | 20% | `OllamaLocalVLMProvider` funcional + benchmark empírico comparativo contra Gemini Cloud. |
| **Ciberseguridad y Riesgos OWASP** | 10% | Mitigaciones implementadas y testeadas en código para `LLM01`, `API3`, Privacidad (Ley 25.326) y `API4`. |
