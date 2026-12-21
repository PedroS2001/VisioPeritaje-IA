# VisioPeritaje IA (`AutoClaim Vision AR`)

Sistema híbrido de peritaje vehicular por visión artificial sobre fotografías de chapistería, detección antifraude por similitud vectorial (`pgvector` HNSW) y liquidación determinística en `Decimal` conforme a Baremo CESVI, catálogo OEM por VIN, franquicias de póliza, Destrucción Total (`>= 80%`) y SLA Art. 56 de la Ley 17.418.

---

## Tabla Obligatoria de Acceso Directo (Producción en Vivo)

| Recurso | URL / Enlace Directo | Estado y Cobertura |
| :--- | :--- | :--- |
| **Repositorio GitHub** | https://github.com/PedroS2001/VisioPeritaje-IA | Historial progresivo de commits atómicos desde Fase 0 hasta Fase 8 |
| **Aplicación Web en Vivo (Vercel)** | https://visio-peritaje-ia.vercel.app | Frontend React 19 + TypeScript + Tailwind CSS (PWA / desktop + móvil `390×844`) |
| **API Backend (Render)** | https://visioperitaje-api.onrender.com | FastAPI + Pydantic v2 + SQLAlchemy 2 Async + Supabase Postgres/`pgvector` + Upstash Redis |
| **Documentación OpenAPI / Swagger** | https://visioperitaje-api.onrender.com/docs | Especificación interactiva OpenAPI v1 con seguridad Bearer JWT |
| **Healthcheck en Vivo** | https://visioperitaje-api.onrender.com/v1/health | Verifica PostgreSQL + extensión `pgvector`, Redis y backend VLM activo |
| **Paquete de Evidencias de Silicio** | [docs/evidencia_entrega_2/README.md](docs/evidencia_entrega_2/README.md) | Índice maestro para Entrega 2: capturas, logs `HTTP 200`, Nielsen, OWASP, Co-Work y Ollama |

> **Nota sobre *cold start* en tier gratuito (Render):** si el backend estuvo inactivo, la primera solicitud HTTP puede demorar ~30–50 s en despertar el contenedor. El cliente web (`frontend/src/api/client.ts`) contempla tolerancia extendida al arranque inicial y botón de reintento.

---

## Credenciales Demo RBAC y Siniestros Precargados

La base de datos productiva y el seed local (`backend/app/seeds/seed_data.py`) incluyen 3 usuarios RBAC multi-tenant (disponibles también con botones de acceso rápido 1-clic en la pantalla de Login cuando `VITE_ENABLE_DEMO_LOGIN=true`):

| Rol RBAC | Email | Contraseña | Perfil Operativo |
| :--- | :--- | :--- | :--- |
| `PERITO_AUDITOR` | `perito@visioperitaje.ar` | `Perito2026!` | Pedro (Perito Senior) — Consola Wireframe 2, cálculo CESVI, ajuste auditado, sign-off ERP, PDF y FinOps |
| `TALLER` | `taller@redhomologada.ar` | `Taller2026!` | Taller Homologado Central (`TAL-CABA-01`) — Captura móvil Wireframe 1, OCR presupuestos, ampliaciones y seguimiento neutro |
| `GERENTE_ANTIFRAUDE` | `fraude@visioperitaje.ar` | `Fraude2026!` | Laura Gerencia Antifraude — Capacidad operativa completa, resolución binaria `EXC-03` (`fraud/clear` / `fraud/reject`) y carga Excel oficial CESVI |

### 4 Siniestros Demo Precargados

| Siniestro | Vehículo / Patente | Escenario Demostrativo | Métricas Clave Verificadas |
| :--- | :--- | :--- | :--- |
| **`#2026-088412`** | Peugeot 208 (`AF-324-KP`) | Réplica 1:1 del Wireframe 2 (sobreprecio en chapa/pintura y óptica intacta) | Presupuesto `ARS 1.420.000,00` vs. Baremo CESVI `ARS 340.000,00` · Ahorro `ARS 1.080.000,00` (`76%`) · Franquicia `ARS 120.000,00` · Neto `ARS 220.000,00` |
| **`#2026-088415`** | Fiat Cronos (`AG-112-TR`) | Regla de Destrucción Total `>= 80.00%` (`EXC-07`) | Ratio `89.85%` respecto a suma asegurada · Requiere confirmación explícita `CONFIRMAR_DESTRUCCION_TOTAL` |
| **`#2026-088419`** | Renault Kangoo (`AF-901-MM`) | Detección de daño preexistente contra inspección previa de póliza | Exclusión determinística automática de pieza marcada en alta de póliza |
| **`#2026-088422`** | Volkswagen Gol Trend (`AE-550-ZX`) | Alerta antifraude `pgvector` por foto reciclada/recortada (`EXC-03`) | Similitud coseno `0.9600 >= 0.88` + alerta EXIF · Liquidación bloqueada hasta resolución de `GERENTE_ANTIFRAUDE` |

---

## Arquitectura Técnica y Principios Innegociables

```mermaid
flowchart TD
    subgraph FRONT["Frontend SPA / PWA (Vercel · React 19 + TS + Tailwind)"]
        M1["Asistente Guiado de Captura (WF 1)<br/>• Silueta SVG en 5 ángulos<br/>• Compresión WebP 1024×1024 en cliente<br/>• Pre-validación óptica Edge (Laplaciano / Brillo)"]
        M2["Consola del Perito Liquidador (WF 2)<br/>• Visor DamageCanvas con BBoxes SVG<br/>• Cotejo Alta Póliza + Similitud pgvector<br/>• Auditoría CESVI + Sign-off ERP + PDF"]
        M3["Dashboard FinOps / Antifraude + ABM<br/>• Tokenomics, USD y Tier VLM<br/>• Circuit Breaker + Cola DLQ<br/>• Semáforo SLA Art. 56 y Carga Excel CESVI"]
    end

    subgraph API["Backend FastAPI (Render · Python 3.12 + Pydantic v2 + SQLAlchemy 2 Async)"]
        SEC["Seguridad OWASP & Multi-Tenant<br/>• JWT + RBAC + RLS PostgreSQL<br/>• Rate Limit Lua/Redis (HTTP 429)<br/>• Sanitizador LLM01 + Máscara PII"]
        ING["Barrera Forense CPU (Costo USD 0)<br/>• MIME/Magic Bytes <= 15 MB + SHA-256<br/>• OpenCV Laplaciano > 100 & Brillo > 30<br/>• ExifRead, ELA, Blur Rostros y WebP 1024"]
        ORQ["Orquestador IA Local-Ready<br/>• Strategy VLMProviderInterface<br/>• Tenacity Backoff + Full Jitter<br/>• Tope USD 0.025/siniestro + DLQ"]
        DET["Motor Determinístico ACID (Decimal)<br/>• Baremo CESVI + Repuestos OEM VIN<br/>• Franquicia + DT 80% + SLA 30 días<br/>• AuditLog + Payload ERP SHA-256"]
    end

    subgraph AI["Proveedores IA Intercambiables (LLM_BACKEND)"]
        GEM["Gemini 3.5 Flash / Flash-Lite<br/>(gemini-3.5-flash · gemini-3.5-flash-lite · Structured Outputs)"]
        OLL["Ollama Local (SLM/VLM)<br/>(qwen2.5vl:7b · JSON Schema / num_ctx)"]
        EMB["Embeddings Visuales 768d<br/>(perceptual_768 / siglip_local)"]
    end

    subgraph DATA["Persistencia Cloud / Local"]
        PG["PostgreSQL + pgvector<br/>• 15 Tablas ACID (+ alembic_version) + RLS forzada<br/>• Índice HNSW Coseno >= 0.88"]
        RED["Redis 7 / Upstash<br/>• Rate Limit, Circuit Breaker y DLQ"]
        OBJ["StorageAdapter (Supabase S3 / MinIO)<br/>• evidence-raw/ + evidence-webp/"]
    end

    M1 -->|"Upload WebP"| SEC
    M2 <-->|"REST JSON Tipado"| SEC
    M3 --> SEC
    SEC --> ING
    ING -->|"HTTP 422 si borrosa/oscura"| M1
    ING --> OBJ
    ING --> RED
    RED --> ORQ
    ORQ --> GEM
    ORQ -.->|"LLM_BACKEND=local_ollama"| OLL
    ORQ --> EMB
    EMB -->|"Similitud Coseno HNSW"| PG
    ORQ -->|"JSON Físico (0 campos monetarios)"| DET
    DET <-->|"SELECT ... FOR UPDATE + AuditLog"| PG
```

### Invariantes Arquitectónicos

1. **Frontera quirúrgica IA vs. Determinismo:** el contrato VLM (`VisionDamageAssessmentResponse` / `VlmPerceptionOutput`) aplica `ConfigDict(extra="forbid")` y tiene **cero campos monetarios** (prohibido devolver precios, horas, paños, franquicias o importes desde el modelo). Todo cálculo financiero se ejecuta en Python con `decimal.Decimal` (`ROUND_HALF_UP`, `0` referencias `float` en `settlement_engine.py`) y columnas SQL `NUMERIC(14,2)`.
2. **Barrera forense a costo USD 0 y compresión WebP en cliente:** el navegador pre-escala y comprime a WebP `1024×1024` (reducción medida en vivo de `2.09 MB → 30.9 KB`, `-99%`) con chequeo óptico preliminar; el backend vuelve a validar en CPU (MIME/magic bytes, tamaño `<= 15 MB`, `SHA-256`, OpenCV varianza Laplaciana `> 100`, brillo medio `> 30`, EXIF, ELA y difuminado de rostros) antes de gastar tokens.
3. **Estrategia "Local-Ready" real:** `VLMProviderInterface` conmuta entre `gemini`, `local_ollama` y `mock` mediante `LLM_BACKEND` sin modificar reglas de negocio ni el motor determinístico.
4. **Blindaje OWASP y Privacidad:** mitigaciones verificadas para `LLM01` (`<untrusted_document_text>`), `API3` (cero secretos en Git, RLS forzada `SET LOCAL app.tenant_id`, RBAC estricto y handler `500` sin stack traces con 7 cabeceras HTTP OWASP), `Privacidad Ley 25.326` (blur facial, stripping EXIF/GPS y máscara PII en logs/prompts) y `API4` (rate limit atómico Lua en Redis, Circuit Breaker `5` fallos → `dlq:vlm_failed` y tope `USD 0.025`/siniestro).

---

## Stack Tecnológico Justificado

| Capa | Tecnología Seleccionada | Justificación Técnica |
| :--- | :--- | :--- |
| **Frontend** | React 19 + TypeScript + Vite + Tailwind CSS | SPA/PWA responsiva sin sobrecarga de SSR; Canvas API nativo para compresión WebP `1024×1024` en cliente, silueta guía SVG y Bounding Boxes SVG interactivos. |
| **Backend API** | Python 3.12 + FastAPI + Pydantic v2 + SQLAlchemy 2 Async | Ecosistema nativo de OpenCV/vision/Decimal; tipado estricto en tiempo de ejecución (`extra="forbid"`), OpenAPI automático y E/S asíncrona de baja latencia hacia BD, S3 y VLM. |
| **Base de Datos** | PostgreSQL 16/17 + extensión `pgvector` (HNSW) + Alembic | Combina transacciones ACID financieras (`SELECT ... FOR UPDATE`, RLS multi-tenant) y búsqueda vectorial de similitud coseno `>= 0.88` en el mismo motor sin sincronizar dos bases distintas. |
| **Caché y Resiliencia** | Redis 7 (local) / Upstash Redis (producción) | Ventana fija atómica Lua para rate limiting OWASP API4, estado compartido del Circuit Breaker, presupuesto diario FinOps y cola `dlq:vlm_failed` (con fallback en memoria para tests). |
| **Object Storage** | `StorageAdapter` sobre S3 (MinIO local / Supabase Storage prod) | Desacopla evidencia cruda inmutable (`evidence-raw/` + `SHA-256`) de la versión normalizada (`evidence-webp/`), evitando inflar tablas relacionales con binarios. |
| **IA Multimodal** | Gemini 3.5 Flash / Flash-Lite (`gemini`) + Ollama (`qwen2.5vl:7b`) + `mock` | Patrón Strategy `VLMProviderInterface`: `gemini-3.5-flash` (Tier 1) y `gemini-3.5-flash-lite` (Tier 2) operan con Structured Outputs bajo SLA `< 6 s` en nube (benchmark previo Gemini Flash `~2.7–3.0 s`, `~USD 0.0013–0.0015`/análisis) y `local_ollama` habilita inferencia on-premise a `USD 0` por token. |
| **Embeddings 768d** | `EmbeddingProviderInterface` (`perceptual_768` / `siglip_local`) | Vectores normalizados de 768 dimensiones compatibles con contenedores de 512 MB RAM en cloud sin OOM y con detección efectiva de recortes/alteraciones de brillo. |
| **Despliegue y CI** | Docker Compose + GitHub Actions + Render + Vercel + Supabase | Entorno local 100% reproducible; CI automático (`ruff`, `pytest`, `alembic`, `npm run build`) en cada push; hosting cloud gratuito verificable en vivo. |

---

## Arranque Rápido en Local (Docker Compose)

### Requisitos
- Docker Desktop / Docker Engine + Docker Compose v2
- Opcional para modo IA local: [Ollama](https://ollama.com) ejecutándose en el host con un modelo multimodal (p. ej. `qwen2.5vl:7b`)

### Pasos de Ejecución

```bash
# 1. Clonar el repositorio
git clone https://github.com/PedroS2001/VisioPeritaje-IA.git
cd VisioPeritaje-IA

# 2. Preparar variables de entorno locales (editar con credenciales propias si se usa Gemini)
cp .env.example .env

# 3. Levantar PostgreSQL (pgvector), Redis, MinIO, Backend FastAPI y Frontend Vite
docker compose up -d --build

# 4. Aplicar migraciones Alembic (esquema ACID, índice HNSW y políticas RLS)
docker exec visio-backend alembic upgrade head

# 5. Cargar dataset seed idempotente (Baremo CESVI, catálogo VIN, usuarios y 4 casos)
docker exec visio-backend python -m app.seeds.seed_data
```

### URLs Locales
- **Frontend Web:** http://localhost:5173
- **Swagger / OpenAPI:** http://localhost:8000/docs
- **Healthcheck API:** http://localhost:8000/v1/health
- **Consola MinIO (S3 local):** http://localhost:9001 (`visioadmin` / `visioadmin123`)

### Conmutación "Local-Ready" con Ollama (`SLMs`)

En `.env` (partiendo de `.env.example`), cambiar únicamente la configuración del proveedor VLM sin alterar el motor determinístico:

```env
LLM_BACKEND=local_ollama
OLLAMA_BASE_URL=http://host.docker.internal:11434
OLLAMA_MODEL=qwen2.5vl:7b
OLLAMA_STRUCTURED_OUTPUTS=true
OLLAMA_NUM_CTX=4096
```

---

## Verificación, Tests, Auditoría OWASP y Benchmark Local

```bash
# Lint y suite completa de tests backend (dentro del contenedor)
docker exec visio-backend ruff check app tests alembic
docker exec visio-backend pytest -v

# Validación de tipos y build de producción del frontend
cd frontend && npm run typecheck && npm run build

# Auditoría OWASP y detección de cero secretos contra entorno local o producción
python scripts/security_audit_check.py --base-url https://visioperitaje-api.onrender.com

# Benchmark empírico Ollama local vs. Gemini Cloud (requiere Ollama activo en host)
python scripts/benchmark_local_ollama.py
```

---

## Documentación y Evidencias del Proyecto

- [`docs/evidencia_entrega_2/README.md`](docs/evidencia_entrega_2/README.md): Paquete consolidado de evidencias de silicio mapeado 1:1 a la rúbrica de Entrega 2.
- [`docs/PLAN_FASE_2.md`](docs/PLAN_FASE_2.md): Hoja de ruta maestra de 9 fases y 46 sub-tareas atómicas (`0.1` → `8.3`).
- [`docs/bitacora_cowork_fase2.md`](docs/bitacora_cowork_fase2.md): Bitácora cronológica de iteraciones Co-Work (Punto 7 de `CoWork_2027_Guia.docx`).
- [`docs/Expediente_Completo_VisioPeritaje_IA.md`](docs/Expediente_Completo_VisioPeritaje_IA.md): Especificación técnica completa de la Entrega 1.
- [`docs/devolucion_profesor.txt`](docs/devolucion_profesor.txt): Devolución docente aplicada (compresión WebP `1024×1024` en cliente).
- [`docs/skills/README.md`](docs/skills/README.md): Índice de customizaciones Co-Work (`AGENTS.md`, 7 skills en `.agents/skills/` y 2 subagentes).
