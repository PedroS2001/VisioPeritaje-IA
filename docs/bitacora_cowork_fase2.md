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

### Iteración #2 · Infraestructura Docker Compose, Blindaje 12-Factor y Reemplazo de Imagen MinIO (2026-12-08)

- **Contexto / Sub-tarea:** Sub-tarea `0.1` (`PLAN_FASE_2.md`).
- **Propuesta inicial:** Levantar la infraestructura local con `pgvector/pgvector:pg16`, `redis:7-alpine`, `minio/minio:latest` y `minio/mc:latest` junto con `.env.example` y `.gitignore` auditado.
- **Incidencia detectada y decisión humana/técnica:** Al ejecutar `docker compose up -d postgres redis minio`, Docker Hub devolvió `pull access denied for minio/minio` porque los repositorios oficiales `minio/minio` y `minio/mc` fueron retirados de Docker Hub y `quay.io/minio/*` exige autenticación (`401`). Se validó la disponibilidad de las imágenes drop-in mantenidas `pgsty/minio:latest` y `pgsty/mc:latest` en Docker Hub, preservando al 100% el contrato S3, puertos (`9000`/`9001`), healthcheck (`/minio/health/live`) e inicialización automática de buckets (`minio-init`).
- **Resultado implementado y verificado:**
  - `docker-compose.yml` con red `visio_net`, volúmenes persistentes, healthchecks en `postgres`, `redis` y `minio`, sidecar `minio-init` creando los buckets `evidence-raw` y `evidence-webp`, y servicios `backend`/`frontend` preparados con `env_file` opcional (`required: false`).
  - `.env.example` completo bajo estándar 12-Factor (sin secretos reales) y `.gitignore` reforzado contra artefactos de Python, Vite, SQLite y claves.
  - Verificación en vivo: `visio-postgres`, `visio-redis` y `visio-minio` en estado `healthy`, `visio-minio-init` exitoso (`exit 0`) con ambos buckets listados, y extensión `vector 1.0.0` confirmada en PostgreSQL 16.

### Iteración #3 · Esqueleto FastAPI, Healthcheck `pgvector` Read-Only y Hardening OWASP Inicial (2026-12-08)

- **Contexto / Sub-tarea:** Sub-tarea `0.2` (`PLAN_FASE_2.md`).
- **Propuesta inicial:** Construir `backend/` sobre `python:3.12-slim` con configuración 12-Factor, logging JSON con `request_id`/`latency_ms`, endpoint `GET /v1/health` verificando Postgres+`pgvector` y Redis, Swagger `/docs` y pruebas iniciales.
- **Decisiones técnicas e incidencias resueltas:**
  - **Detección read-only de `pgvector` previa a migraciones:** en PostgreSQL 16 la extensión `vector` (`1.0.0`) figura disponible en `pg_available_extensions` antes de ejecutar `CREATE EXTENSION vector` en la migración `0001_initial_schema.py` (sub-tarea `1.1`). Para mantener `GET /v1/health` libre de efectos DDL, consulta en solo lectura tanto `pg_extension` como `pg_available_extensions`.
  - **Entorno Docker Python 3.12 vs. host Windows Python 3.14:** el host carece de `ruff`/`pytest` y corre Python 3.14, mientras que la imagen oficial `python:3.12-slim` falló inicialmente en BuildKit por un error TLS transitorio al pedir token anónimo a `auth.docker.io`. Se descargó la imagen con `docker pull python:3.12-slim` y se ejecutó toda la suite (`ruff`, `pytest` y `uvicorn`) dentro de `visio-backend`.
  - **Parseo 12-Factor de `CORS_ORIGINS` y cabeceras OWASP compatibles con Swagger:** `cors_origins` se declaró como `str` con propiedad `cors_origins_list` para soportar CSV de `.env` sin errores de decodificación JSON en `pydantic-settings`, y la cabecera `Content-Security-Policy` diferencia rutas de documentación (`/docs`, `/redoc`, `/openapi.json`) de los endpoints JSON (`default-src 'none'`), aplicando también cabeceras OWASP y `request_id` en el handler global `500` sin exponer stack traces.
  - **Privacidad Ley 25.326 en logs:** `JsonFormatter` enmascara emails, CUIT/CUIL, CBU, DNI y teléfonos `+54` antes de serializar cada línea JSON.
- **Resultado implementado y verificado:**
  - `backend/pyproject.toml`, `backend/Dockerfile`, `backend/.dockerignore`, `backend/app/main.py`, `backend/app/core/config.py`, `backend/app/core/logging.py`, `backend/app/api/v1/health.py`, `backend/app/api/v1/router.py` y `backend/tests/test_health.py`.
  - Verificación en vivo: `GET /v1/health` → `HTTP 200` (`postgres_pgvector: true`, `redis: true`), `GET /docs` → `200`, logs JSON con `request_id` y `latency_ms`, `ruff check app tests` sin errores y `pytest -v` con `7 passed`.

### Iteración #4 · Esqueleto Frontend React 19 + Vite 6 + Tailwind v4, Docker y Pipeline CI (2026-12-08)

- **Contexto / Sub-tarea:** Sub-tarea `0.3` (`PLAN_FASE_2.md`).
- **Propuesta inicial:** Implementar el esqueleto SPA en `frontend/` con estética Enterprise Dark (`#0b1120` y `#111827`), cliente HTTP tipado consultando `/v1/health`, `frontend/Dockerfile` y workflow `.github/workflows/ci.yml`.
- **Decisiones técnicas e incidencias resueltas:**
  - **Estética Enterprise Dark y accesibilidad base (Nielsen #1, #2, #3 y #9):** Se adoptó Tailwind CSS v4 (`@tailwindcss/vite`) con tokens `#0b1120` / `#111827`, `<meta name="color-scheme" content="dark">` para evitar destellos blancos iniciales, landmarks semánticos (`skip-link`, `<header>`, `<nav>`, `<main>`, `<footer>`), badge en vivo `role="status" aria-live="polite"` y cliente `src/api/client.ts` con `AbortController` combinado (timeout de 5 s + cancelación explícita en curso) y mensajes claros sin tracebacks.
  - **BuildKit TLS en descarga de `node:22-alpine`:** Al igual que en la sub-tarea `0.2`, `docker compose up -d --build frontend` falló inicialmente por certificado TLS al solicitar metadata anónima a `auth.docker.io`. Se descargó la imagen base con `docker pull node:22-alpine` y luego el contenedor `visio-frontend` compiló y levantó correctamente en `:5173`.
  - **Pipeline CI realista con servicios híbridos:** El test de integración `test_health_live_integration` requiere conexiones reales, por lo que `.github/workflows/ci.yml` levanta servicios `pgvector/pgvector:pg16` y `redis:7-alpine` con healthchecks para ejecutar `ruff check app tests` y `pytest -v`, en paralelo con el job `frontend` (`npm ci` + `npm run build`).
- **Resultado implementado y verificado:**
  - `frontend/` (`package.json`, `package-lock.json`, `tsconfig*.json`, `vite.config.ts`, `index.html`, `Dockerfile`, `.dockerignore`, `src/index.css`, `src/types/domain.ts`, `src/api/client.ts`, `src/components/AppShell.tsx`, `src/App.tsx`, `src/main.tsx`) y `.github/workflows/ci.yml`.
  - Verificación en vivo: `npm run build` (`tsc -b && vite build`) exitoso sin errores, `ruff` + `pytest` (`7 passed`) en `visio-backend`, y visualización en `http://localhost:5173` confirmando el badge verde `API Conectada · HTTP 200` conectado a PostgreSQL+`pgvector` y Redis.

### Iteración #5 · Desdoblamiento de Sub-tarea 1.1 (`1.1a`/`1.1b`), Modelos ACID y Contexto RLS con `asyncpg` (2026-12-08)

- **Contexto / Sub-tarea:** Sub-tarea `1.1a` (`PLAN_FASE_2.md`).
- **Decisión humana / ajuste de alcance:** El equipo decidió desdoblar la sub-tarea `1.1` en **`1.1a` (Engine async multi-tenant + 15 modelos ORM ACID)** y **`1.1b` (Migración Alembic + índice `pgvector` HNSW + políticas RLS)** para mantener commits atómicos más pequeños, separar riesgos de modelado de dominio vs. DDL PostgreSQL y preservar la numeración posterior (`1.2 -> 7.3`).
- **Decisiones técnicas e incidencias resueltas:**
  - **Compatibilidad `asyncpg` para `SET LOCAL app.tenant_id`:** En PostgreSQL, la sentencia `SET LOCAL app.tenant_id = :val` no admite parámetros bind (`$1`) en el protocolo extendido de `asyncpg`. Se implementó `set_tenant_context` validando estrictamente el UUID (`UUID(...)`) y ejecutando `SELECT set_config('app.tenant_id', :tenant_id, true)`, equivalente transaccional exacto sin interpolación de strings (prevención de SQL injection) y sin contaminación entre sesiones del pool.
  - **Frontera quirúrgica IA vs. Determinismo en el esquema relacional:** Se modelaron las 15 entidades ACID con `Numeric(14, 2)` para todo importe/baremo/franquicia, `DateTime(timezone=True)` en todos los timestamps, índices en todas las FKs y `Vector(768)` en `FotoSiniestro`, dejando `DeteccionPiezaIA` y `DictamenPericialIA` libres de montos de siniestro o baremo (solo telemetría FinOps `telemetry_estimated_cost_usd`).
- **Resultado implementado y verificado:**
  - `backend/pyproject.toml` (`pgvector`, `alembic`), `backend/app/core/database.py`, `backend/app/main.py`, paquete `backend/app/models/` (`__init__.py`, `enums.py`, `identity.py`, `policy.py`, `claim.py`, `ai_assessment.py`, `catalog.py`, `settlement.py`) y `backend/tests/test_models.py`.
  - Verificación en vivo en `visio-backend`: `ruff check app tests` limpio, `pytest -v` con `14 passed` (incluyendo verificación de GUC `app.tenant_id` contra PostgreSQL 16 real) y `GET /v1/health` → `HTTP 200`.

### Iteración #6 · Migración Alembic `0001_initial_schema`, Índice HNSW y RLS Verificado sin Superuser (2026-12-08)

- **Contexto / Sub-tarea:** Sub-tarea `1.1b` (`PLAN_FASE_2.md`).
- **Decisiones técnicas e incidencias resueltas:**
  - **Límite de 63 caracteres en identificadores PostgreSQL:** Durante la primera ejecución de `alembic upgrade head`, SQLAlchemy detectó que 3 nombres explícitos (`ck_dictamenes_periciales_ia_dictamen_completion_tokens_no_negativos` y dos FKs en `liquidaciones_oficiales`) superaban el máximo de 63 bytes de PostgreSQL (`IdentifierError`). Se acortaron explícitamente por debajo de 45 caracteres manteniendo claridad semántica y se revalidó el roundtrip completo `upgrade head` → `downgrade base` → `upgrade head`.
  - **Políticas RLS optimizadas con InitPlan + rama pre-auth acotada para login cloud:** Todas las 15 tablas activan `ENABLE` + `FORCE ROW LEVEL SECURITY` evaluando `(SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid)` una sola vez por consulta (InitPlan). En `users` se añadió una rama de lectura acotada por `app.auth_lookup_email` cuando `app.tenant_id` es nulo para permitir `POST /v1/auth/login` en bases cloud no-superuser sin abrir lecturas cruzadas ni escrituras fuera del tenant.
  - **Prueba real con rol `NOSUPERUSER NOBYPASSRLS`:** En PostgreSQL los superusuarios omiten RLS, por lo que `test_migrations_rls.py` crea temporalmente un rol `visio_rls_test_role` con `SET LOCAL ROLE` y verifica fail-closed sin contexto (`0` filas), lookup acotado por email, aislamiento Tenant A vs. Tenant B y bloqueo de escritura cruzada (`WITH CHECK`).
- **Resultado implementado y verificado:**
  - `backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/script.py.mako`, `backend/alembic/versions/0001_initial_schema.py`, actualización de `backend/Dockerfile`, `.github/workflows/ci.yml` y `backend/tests/test_migrations_rls.py`.
  - Verificación en vivo: `alembic upgrade head` → `downgrade base` → `upgrade head` limpio, `pg_extension` (`vector 1.0.0`), `pg_indexes` confirmando `ix_fotos_siniestro_embedding_siglip_768_hnsw` (`USING hnsw`, `vector_cosine_ops`, `m='16'`, `ef_construction='64'`), `ruff check app tests alembic` sin errores, `pytest -v` con `19 passed` y `GET /v1/health` con `pgvector_extension_installed: true`.

### Iteración #7 · Autenticación JWT (`PyJWT` + Argon2id), RBAC y Contexto Multi-Tenant RLS (2026-12-08)

- **Contexto / Sub-tarea:** Sub-tarea `1.2` (`PLAN_FASE_2.md`).
- **Decisiones técnicas e incidencias resueltas:**
  - **Hashing Argon2id + `PyJWT` (sin librerías deprecadas):** Se adoptó `argon2-cffi` (parámetros OWASP compatibles con contenedores de 512 MB RAM) y `PyJWT` exigiendo `algorithms=[cfg.jwt_algorithm]` y lista explícita de claims requeridos (`sub`, `tenant_id`, `rol`, `exp`, `iat`, `type`) para bloquear ataques `alg: none` y confusión de algoritmo, además de verificación dummy Argon2id en correos inexistentes (mitigación de enumeración por timing).
  - **Flujo pre-auth compatible con RLS `NOSUPERUSER`:** En `POST /v1/auth/login`, `set_auth_lookup_email` limpia `app.tenant_id` y fija `app.auth_lookup_email` mediante `set_config(..., true)` para resolver el usuario sin abrir lecturas cruzadas; tras validar credenciales, `clear_auth_lookup_email` + `set_tenant_context` activan el aislamiento estricto del tenant antes de leer `tenants` y emitir el JWT. En rutas autenticadas, `get_tenant_db_session` inyecta `SET LOCAL app.tenant_id` desde el JWT y `get_current_user` revalida vigencia de usuario, tenant y rol contra PostgreSQL.
  - **Propagación de cabeceras en `HTTPException` y bug de expiración detectado por test:** Se actualizó `_build_error_response` en `main.py` para propagar `exc.headers` (`WWW-Authenticate: Bearer` en `401`). Durante la primera corrida de `pytest`, el test unitario de expiración detectó que `create_access_token` forzaba `max(1, ...)` en el cálculo de `exp`, impidiendo emitir tokens expirados con `expires_delta` negativo; se corrigió usando `exp = now + lifetime` y `expires_in = max(0, ...)`.
- **Resultado implementado y verificado:**
  - `backend/pyproject.toml`, `backend/app/core/database.py`, `backend/app/core/security.py`, `backend/app/main.py`, `backend/app/schemas/` (`__init__.py`, `auth.py`), `backend/app/api/v1/auth.py`, `backend/app/api/v1/router.py` y `backend/tests/test_auth.py`.
  - Verificación en vivo en `visio-backend`: `ruff check app tests alembic` sin errores, `pytest -v` con `24 passed` (incluyendo prueba real bajo rol `NOSUPERUSER NOBYPASSRLS` validando `/v1/auth/login` + aislamiento Tenant A vs. Tenant B), `GET /v1/health` → `200`, `GET /v1/auth/me` sin token → `401` con `WWW-Authenticate: Bearer` y rutas expuestas en `/openapi.json`.

### Iteración #8 · Dataset Seed Idempotente, Baremo CESVI, Catálogo VIN y `GET /v1/claims` (2026-12-08)

- **Contexto / Sub-tarea:** Sub-tarea `1.3` (`PLAN_FASE_2.md`).
- **Decisiones técnicas e incidencias resueltas:**
  - **Idempotencia compatible con RLS desde la primera línea:** `seed_demo_data` fija UUIDv5 determinísticos y ejecuta `await set_tenant_context(session, DEMO_TENANT_ID)` al abrir la transacción antes de leer o insertar en `tenants` y sus 14 tablas dependientes, garantizando funcionamiento tanto en Docker local como en roles `NOSUPERUSER` de producción.
  - **Paridad matemática al centavo con Wireframe 2 y casos borde:** Se poblaron las 48 reglas de `BaremoCesvi` (`12` piezas × `4` severidades, tarifa chapa `\$40.000/h`, pintura `\$90.000/paño`), `36` ítems OEM de `CatalogoRepuestosVin` (`8AD2C5F2` Peugeot 208 2023, `8AP359A2` VW Cronos 2022, `8AJBA3CD` Toyota Hilux 2024) y los 4 siniestros demo (`#2026-088412` con `\$1.420.000` vs. `\$340.000` y `\$220.000` neto; `#2026-088415` con Destrucción Total `89.85%`; `#2026-088419` con preexistencia en `PIEZA_PARAGOLPES_TRAS`; `#2026-088422` con embeddings unitarios 768d cuya similitud coseno real en `pgvector` es `0.9600 >= 0.88`).
  - **Endpoint inicial `GET /v1/claims` con aislamiento RBAC:** Se implementó el listado protegido por JWT y RLS filtrando automáticamente a los siniestros propios (`creado_por_user_id == current_user.id`) cuando el rol es `TALLER`, y exponiendo los 4 casos del tenant para `PERITO_AUDITOR` y `GERENTE_ANTIFRAUDE`.
- **Resultado implementado y verificado:**
  - `backend/app/seeds/` (`__init__.py`, `seed_data.py`), `backend/app/schemas/claim.py`, `backend/app/schemas/__init__.py`, `backend/app/api/v1/claims.py`, `backend/app/api/v1/router.py` y `backend/tests/test_seed.py`.
  - Verificación en vivo: doble ejecución consecutiva de `python -m app.seeds.seed_data` devolviendo conteos idénticos (`tenants: 1, users: 3, baremo_cesvi: 48, catalogo_repuestos_vin: 36, siniestros: 4`), `ruff check app tests alembic` limpio, `pytest -v` con `27 passed` y consulta `GET /v1/claims` autenticada devolviendo los 4 escenarios demo.

### Iteración #9 · Adaptador de Almacenamiento S3/MinIO (`StorageAdapter`) con Inmutabilidad WORM (2026-12-08)

- **Contexto / Sub-tarea:** Sub-tarea `2.1` (`PLAN_FASE_2.md`).
- **Decisiones técnicas e incidencias resueltas:**
  - **Separación estricta `evidence-raw/` (WORM) vs. `evidence-webp/` y compatibilidad con claves sembradas:** `StorageAdapter` separa físicamente ambos buckets mediante `S3StorageAdapter` (`boto3`) y `LocalStorageAdapter` (fallback en disco con sidecar `.meta/*.json` y escritura atómica). En `evidence-raw/`, `put_raw` aplica inmutabilidad lógica WORM verificando `SHA-256` (idempotente ante reintentos idénticos y `ImmutableEvidenceError` ante colisión de clave con bytes distintos), mientras `put_webp`/`delete_webp` permiten regenerar derivados normalizados. `normalize_object_key` bloquea *path traversal* y evita doble prefijo cuando una clave ya viene con `<bucket>/...` (como las sembradas en `seed_data.py`).
  - **Compatibilidad MinIO (`path-style`), concurrencia async y CI sin MinIO:** `S3StorageAdapter` configura `signature_version="s3v4"` y `s3={"addressing_style": "path"}` cuando `S3_ENDPOINT_URL` está presente, crea buckets faltantes en forma lazy (`ensure_buckets`) y delega llamadas síncronas `boto3`/filesystem mediante `asyncio.to_thread` para no bloquear el *event loop* de FastAPI. En `.github/workflows/ci.yml` se fijó `STORAGE_BACKEND=local` para el job de `pytest` (que levanta Postgres+`pgvector` y Redis), manteniendo la prueba real contra MinIO activa en el entorno Docker local.
  - **Sanitización de estilo en CI (`ruff`):** Durante la verificación inicial, `ruff` reportó 3 líneas > 100 caracteres (`E501`) en `storage.py` y `test_storage.py`, corregidas antes de reconstruir el contenedor.
  - **Resultado implementado y verificado:**
  - `backend/pyproject.toml` (`boto3`), `backend/app/services/` (`__init__.py`, `storage.py`), `backend/app/main.py` (`lifespan`), `.github/workflows/ci.yml` y `backend/tests/test_storage.py`.
  - Verificación en vivo en `visio-backend`: `ruff check app tests alembic` limpio, `pytest -v` con `34 passed` (incluyendo `test_minio_live_write_read_exact_bytes_and_immutability` contra `visio-minio` recuperando bytes idénticos, `SHA-256` exacto e inmutabilidad WORM) y `GET /v1/health` → `HTTP 200`.

### Iteración #10 · Pipeline Forense CPU a Costo USD 0 (`forensics.py`) y Optimización 4K `< 800 ms` (2026-12-08)

- **Contexto / Sub-tarea:** Sub-tarea `2.2` (`PLAN_FASE_2.md`).
- **Decisiones técnicas e incidencias resueltas:**
  - **Presupuesto estricto `< 800 ms` en imágenes 4K (`3840x2160`):** En la primera corrida de pruebas dentro de `visio-backend` (`python:3.12-slim`), el cálculo de `cv2.Laplacian(gray, cv2.CV_64F).var()` en NumPy (`256 ms`) más el análisis ELA a 2048 px (`153 ms`) empujó una imagen 4K al límite del timeout duro de `800 ms` (`ForensicsTimeoutError`). Se reemplazó `.var()` de NumPy por `cv2.meanStdDev(laplacian)` en C++ SIMD (bajando la etapa óptica de `256 ms` a `~58 ms` con idéntico resultado matemático) y se normalizó el muestreo ELA a `max_dim = 1024`, ejecutando el Haar Cascade únicamente sobre el lienzo WebP normalizado `1024x1024` (donde también se anonimiza para `evidence-webp/` y el VLM).
  - **Separación `EXC-01` (rechazo 422) vs. `EXC-02` (alerta sin bloqueo) y soporte Canvas API:** Las fotos con varianza del Laplaciano `<= 100` o brillo medio `<= 30` abortan *fail-fast* (`OpticalQualityError`, `HTTP 422`) antes de ejecutar EXIF, ELA o Haar Cascade (`USD 0` de IA). En cambio, la ausencia de EXIF (caso WebP generado por Canvas API en navegador) no dispara `alerta_exif`; esta solo se activa ante inconsistencias reales (`EXIF_DATE_AFTER_REPORT`, `EXIF_DATE_IN_FUTURE`, `EXIF_DATE_BEFORE_OCCURRENCE` o distancia Haversine GPS `> 50 km`).
  - **Privacidad en origen (Ley 25.326) y protección de memoria:** Se aplicó validación por *magic bytes* (JPEG/PNG/WebP), límite físico de `15 MB`, cota `forensics_max_pixels = 40_000_000` contra *decompression bombs*, difuminado gaussiano sobre ROIs detectados y exportación WebP `1024x1024` (calidad `85`, *letterbox*) sin copiar metadatos EXIF/GPS al derivado.
- **Resultado implementado y verificado:**
  - `backend/pyproject.toml` (`opencv-python-headless`, `Pillow`, `ExifRead`, `numpy`), `backend/app/core/config.py`, `backend/app/services/forensics.py`, `backend/app/services/__init__.py`, `backend/app/main.py` (`lifespan`) y `backend/tests/test_forensics.py`.
  - Verificación en vivo en `visio-backend`: `ruff check app tests alembic` sin errores, `pytest tests/test_forensics.py -v` (`8 passed`), `pytest -v` completo (`42 passed`) y `GET /v1/health` → `HTTP 200`.

### Iteración #11 · Endpoints de Siniestros, Ingesta Forense `upload-pack` y Entrega de Evidencia (2026-12-08)

- **Contexto / Sub-tarea:** Sub-tarea `2.3` (`PLAN_FASE_2.md`).
- **Decisiones técnicas e incidencias resueltas:**
  - **Validación atómica en 4 pasadas antes de encolar en Redis:** En `POST /v1/claims/{claim_id}/evidence/upload-pack`, toda la batería de imágenes se valida primero en CPU (`ForensicsPipeline.process_image_async`), rechazando fotos borrosas/oscuras (`EXC-01` → `HTTP 422` en `< 50 ms`, medido en `~28 ms` en contenedor) sin escribir ni una sola foto válida de un lote mixto en Object Storage ni en PostgreSQL. Tras superar el filtro forense, se persiste `evidence-raw/` (WORM) y `evidence-webp/` (`1024x1024` anonimizado), se ejecuta `await db.commit()` antes de encolar en `queue:evidence_analysis` (eliminando *race conditions* de lectura del worker y respetando `set_config(..., true)` de RLS), con degradación controlada a `DEGRADED_INLINE` si Redis no responde.
  - **Protección de privacidad Ley 25.326 y control IDOR en imágenes:** `GET /v1/claims/{claim_id}/evidence/{foto_id}/image` exige aislamiento por `tenant_id` y propiedad del siniestro para `TALLER`, entregando por defecto la copia WebP anonimizada (`X-Evidence-SHA256` y `ETag`) y restringiendo `?variant=raw` exclusivamente a `PERITO_AUDITOR` y `GERENTE_ANTIFRAUDE` (`HTTP 403` para talleres).
  - **Dependencia `python-multipart` y formato `httpx` multipart:** Se incorporó `python-multipart` en `backend/pyproject.toml` y el handler global `ForensicsError` en `main.py`. Durante el desarrollo de `test_claims.py`, el lote mixto con lista de tuplas en `data=` disparó un error de *stream* síncrono en `httpx.AsyncClient`; se corrigió enviando `data={"angulos": [...]}` como diccionario multipart estándar.
- **Resultado implementado y verificado:**
  - `backend/pyproject.toml`, `backend/app/main.py`, `backend/app/schemas/claim.py`, `backend/app/schemas/__init__.py`, `backend/app/api/v1/claims.py` y `backend/tests/test_claims.py`.
  - Verificación en vivo en `visio-backend`: `ruff check app tests alembic` limpio, `pytest -v` completo con `47 passed` (incluyendo los 5 casos de `test_claims.py` e integración real contra MinIO y Redis), `GET /v1/health` → `HTTP 200` y rutas `/v1/claims*` expuestas en `/openapi.json`.

### Iteración #12 · Contrato Pydantic Cerrado sin Montos y Sanitizador OWASP LLM01 (2026-12-08)

- **Contexto / Sub-tarea:** Sub-tarea `3.1` (`PLAN_FASE_2.md`).
- **Decisiones técnicas e incidencias resueltas:**
  - **Frontera quirúrgica IA vs. Determinismo reforzada en Pydantic v2:** Se definieron `VlmPerceptionOutput`, `DetectedDamageItem`, `PreexistenceCheck`, `TokensUsage`, `AiExecutionTelemetry`, `FraudAndDuplicateScreening`, `VisionDamageAssessmentResponse` y `AnalyzeDamageRequest` con `ConfigDict(extra="forbid")` en todos los niveles y cero campos monetarios de siniestro. Se validaron coordenadas normalizadas finitas `[ymin, xmin, ymax, xmax]` en `[0.0, 1.0]` (rechazando booleanos, `NaN`/`inf` y cajas invertidas), consistencia entre `TechnicalAction.REEMPLAZAR`/`SIN_DANO_NO_INTERVENIR` y `requires_piece_replacement`, y cuantización `Decimal` (`ROUND_HALF_UP`).
  - **Defensa en profundidad OWASP LLM01 + Ley 25.326:** `sanitize_untrusted_text` y `build_sanitized_vlm_prompt` normalizan Unicode (`NFKC`) para neutralizar variantes *fullwidth* (`＜/untrusted_document_text＞`), eliminan caracteres de control y bidireccionales/zero-width, aplican `mask_pii` sobre DNI, CUIT/CUIL, CBU, emails y teléfonos, reemplazan delimitadores/tokens de rol (`</untrusted_document_text>`, `<|im_start|>`, `[INST]`, `<<SYS>>`, `### System:`) por `[NEUTRALIZED_TOKEN]`, registran patrones semánticos de inyección y encapsulan todo texto externo en `<untrusted_document_text source="...">...</untrusted_document_text>` garantizando que el cuerpo truncado jamás cierre la etiqueta.
- **Resultado implementado y verificado:**
  - `backend/app/schemas/vision.py`, `backend/app/schemas/__init__.py`, `backend/app/services/vlm/__init__.py`, `backend/app/services/vlm/sanitizer.py` y `backend/tests/test_vision_contract.py`.
  - Verificación en vivo en `visio-backend`: `ruff check app tests alembic` sin errores, `pytest tests/test_vision_contract.py -v` (`32 passed`) y suite completa `pytest -v` (`79 passed`).

### Iteración #13 · Proveedores VLM Intercambiables bajo Patrón Strategy (`gemini` / `local_ollama` / `mock`) (2026-12-08)

- **Contexto / Sub-tarea:** Sub-tarea `3.2` (`PLAN_FASE_2.md`).
- **Decisiones técnicas e incidencias resueltas:**
  - **Interfaz común + transporte HTTP asíncrono compartido:** Se incorporaron `httpx` y `tenacity` en `[project].dependencies` (`backend/pyproject.toml`) y se implementó `VLMProviderInterface` en `base.py` con jerarquía tipada de excepciones (`VLMTransientError` vs. `VLMPermanentError`), helper compartido `post_vlm_json` con timeouts explícitos (`2.000 ms` conexión / `6.000 ms` lectura) y parser tolerante a bloques Markdown JSON (`extract_json_object` + `parse_vlm_perception` validado contra `VlmPerceptionOutput` con `extra="forbid"`).
  - **Gemini Cloud sin fuga de credenciales en URL y schema compatible v1beta:** `GeminiVLMProvider` envía `x-goog-api-key` por cabecera HTTP (nunca en *query string*), opera con **`gemini-3-flash-preview`** (configurable vía `GEMINI_MODEL_TIER1` y `GEMINI_MODEL_TIER2` para ruteo Tier 1 / Tier 2), declara un `responseSchema` compatible con Gemini REST v1beta sin `$defs` ni `additionalProperties`, y calcula `estimated_cost_usd` en `Decimal` (`ROUND_HALF_UP`).
  - **Paridad Local-Ready real (`local_ollama`) y determinismo CI (`mock`):** `OllamaLocalVLMProvider` opera contra `/api/chat` con `format: "json"`, imágenes base64 y costo `USD 0.000000` (`VlmModelTier.LOCAL_OLLAMA`), mientras `MockVLMProvider` soporta piezas sugeridas, preexistencias y señal mecánica interna `EXC-06` sin tráfico externo; `create_vlm_provider` conmuta exclusivamente vía `LLM_BACKEND`.
- **Resultado implementado y verificado:**
  - `backend/pyproject.toml`, `backend/app/services/vlm/__init__.py`, `backend/app/services/vlm/base.py`, `backend/app/services/vlm/gemini_provider.py`, `backend/app/services/vlm/ollama_provider.py`, `backend/app/services/vlm/mock_provider.py` y `backend/tests/test_vlm_providers.py`.
  - Verificación en vivo en `visio-backend`: `ruff check app tests alembic` limpio, `pytest tests/test_vlm_providers.py -v` (`18 passed`) y suite completa `pytest -v` (`97 passed`).

### Iteración #14 · Embeddings Visuales 768d, Detección Antifraude `pgvector` HNSW y Estabilización de Test Forense (2026-12-08)

- **Contexto / Sub-tarea:** Sub-tarea `3.3` (`PLAN_FASE_2.md`).
- **Decisiones técnicas e incidencias resueltas:**
  - **Descriptor perceptual de 768 dimensiones cloud-safe (`perceptual_768`):** Para evitar OOM en contenedores free-tier (`512 MB RAM`) manteniendo separación robusta ante recortes y variaciones de iluminación, `Perceptual768EmbeddingProvider` estandariza la luminancia `L` (LAB) a cero-media/varianza-unitaria y combina 4 bloques normalizados (`192` DCT 2D AC full + centro 85%, `256` pirámide de gradientes Sobel, `192` pirámide cromática LAB/HSV y `128` energía de textura multiescala) con norma L2 unitaria y conmutación limpia a `SigLipLocalEmbeddingProvider` (`siglip_local`) mediante `EMBEDDING_PROVIDER`. Medición empírica: similitud coseno `0.9395` ante recorte del 5% + brillo `* 1.2 + 30` + WebP vs. `0.3883` en escena distinta.
  - **Consulta `pgvector` HNSW bajo RLS y timeout de 500 ms:** `search_similar_claim_photos` fija `SET LOCAL statement_timeout = '500ms'` antes de la búsqueda por `cosine_distance` (y lo restaura a `'0'` en `finally`), excluye fotografías del mismo `claim_id` y respeta aislamiento `tenant_id` bajo RLS `NOSUPERUSER NOBYPASSRLS`. Ante similitud `>= 0.88`, `compute_and_screen_claim_photos` activa `flag_sospecha_fraude = True` y `twin_claim_id` (`EXC-03`).
  - **Hallazgo en suite completa (`test_claims.py`):** Al crecer la suite a 102 pruebas, `test_upload_pack_blurry_422_valid_202_exif_atomicity_and_image_access` falló por un *warmup* previo que cortocircuitaba en `_parse_angles` antes de tocar `ForensicsPipeline` más picos de scheduler en Docker Desktop (~87 ms en muestra única frente a `23.81 ms` reales de endpoint y `4.54 ms` de `process_image`). Se corrigió el *warmup* real con `AnguloFoto.FRONTAL` y se midió el mínimo de 3 muestras manteniendo la aserción estricta `< 50.0 ms`.
- **Resultado implementado y verificado:**
  - `backend/app/services/embeddings.py`, `backend/app/services/__init__.py`, `backend/app/main.py`, `backend/tests/test_pgvector_fraud.py` y `backend/tests/test_claims.py`.
  - Verificación en vivo en `visio-backend`: `ruff check app tests alembic` limpio, `pytest tests/test_pgvector_fraud.py -v` (`5 passed`) y suite completa `pytest -v` (`102 passed`).

### Iteración #15 · Orquestador Resiliente (`analyze-damage`), Circuit Breaker Redis, DLQ y Tope FinOps (2026-12-08)

- **Contexto / Sub-tarea:** Sub-tarea `3.4` (`PLAN_FASE_2.md`).
- **Decisiones técnicas e incidencias resueltas:**
  - **Cadena de resiliencia ordenada (Barrera USD 0 -> `pgvector` -> LLM01 -> FinOps -> Circuit Breaker/Tenacity -> ACID):** `VLMOrchestrator` rechaza con `HTTP 422` (`0` llamadas VLM) si no hay fotos validadas por CPU, computa embeddings 768d + screening HNSW (`EXC-03`), sanitiza textos externos (`build_sanitized_vlm_prompt`), verifica tope FinOps en PostgreSQL + Redis (`USD 0.025`/siniestro y techo diario, degradando `TIER_2 -> TIER_1` a partir de `USD 0.015` y abortando con `EXCESO_CUOTA_TOKENS` al superar el tope), reintenta errores transitorios con `tenacity` (`min(8s, 2^n * 0.5s + rand(0,1s))`, máx. 3 reintentos), abre `RedisCircuitBreaker` tras 5 fallos consecutivos en 30 s, intenta failover opcional y deriva a `dlq:vlm_failed` + `DERIVADO_PERITAJE_MANUAL` preservando `sla_vencimiento_art56`.
  - **Cruce determinístico de preexistencias y `EXC-06`:** Tras recibir `VlmPerceptionOutput` sin campos monetarios, el orquestador cruza `vehiculo.fotos_inspeccion_previa[].danos_preexistentes_json` para forzar `present_in_onboarding_photos = True` cuando corresponda, activa `flag_requiere_fosa_mecanica` ante señal mecánica interna y persiste `DictamenPericialIA` y `DeteccionPiezaIA` en transacción ACID.
  - **Evidencia de silicio en vivo:** Se capturó respuesta real `HTTP 200` de `POST /v1/claims/{claim_id}/analyze-damage` en `docs/evidencia_entrega_2/phase3_analyze_damage_http200.json` (`X-Request-ID: de1aa72e635545899af654f670d8f959`, `latency_ms: 12`, `total_tokens: 735`, `estimated_cost_usd: "0.001500"`).
- **Resultado implementado y verificado:**
  - `backend/app/services/vlm/orchestrator.py`, `backend/app/services/vlm/__init__.py`, `backend/app/api/v1/claims.py`, `backend/app/main.py`, `backend/tests/test_vlm_resilience.py` y `docs/evidencia_entrega_2/phase3_analyze_damage_http200.json`.
  - Verificación en vivo en `visio-backend`: `ruff check app tests alembic` limpio, `pytest tests/test_vlm_resilience.py -v` (`7 passed`), suite completa `pytest -v` (`109 passed`), `GET /v1/health` → `HTTP 200` y `/openapi.json` exponiendo `/v1/claims/{claim_id}/analyze-damage`.

### Iteración #16 · Auditoría Adversarial `red-team-auditor` al Cierre de Fase 3 y Hardening (2026-12-08)

- **Contexto / Sub-tarea:** Cierre de Fase 3 (`PLAN_FASE_2.md`, verificación independiente con subagente `red-team-auditor`).
- **Hallazgos confirmados sin vulnerabilidades:** Frontera quirúrgica IA vs. Determinismo (`extra="forbid"`, cero campos monetarios en dictámenes, `Numeric(14,2)` en tablas ACID), barrera forense a costo `USD 0`, aislamiento RLS/RBAC multi-tenant, encapsulamiento `<untrusted_document_text>` OWASP LLM01, difuminado de rostros y preservación de `sla_vencimiento_art56`.
- **Hallazgos detectados por el subagente y mitigaciones aplicadas:**
  1. **Máquina de estados en `analyze-damage` (`HIGH`):** Un siniestro cerrado o bloqueado (`LIQUIDADO_OFICIAL`, `DESTRUCCION_TOTAL`, `RECHAZADO`, `BLOQUEADO_ANTIFRAUDE`) podía ser re-analizado. Se incorporó validación estricta rechazando con `HTTP 409 Conflict`.
  2. **Transacción SQL ante timeout de `pgvector` (`HIGH`):** `statement_timeout = '500ms'` podía abortar toda la sesión SQL y restauraba a `'0'` en lugar del valor previo. Se aisló la consulta HNSW dentro de `SAVEPOINT` (`db.begin_nested()`), se restauró el `SHOW statement_timeout` previo y el orquestador degrada limpiamente `ScreeningTimeoutError` a `DERIVADO_PERITAJE_MANUAL` + DLQ (`PGVECTOR_SCREENING_TIMEOUT`).
  3. **TOCTOU FinOps y techo diario volátil (`MEDIUM`):** Se agregó bloqueo pesimista `SELECT ... FOR UPDATE` por `siniestro.id`, cálculo del gasto diario UTC en `DictamenPericialIA` (`PostgreSQL`) combinado con `INCRBY` entero en micro-dólares sobre Redis (cero `float`), `maxOutputTokens=2048` + `thinkingBudget=0` + conteo de `thoughtsTokenCount` en Gemini 3 (`gemini-3-flash-preview`) y `num_predict=2048` en Ollama.
  4. **Privacidad PII Ley 25.326 y Storage (`MEDIUM`):** Se amplió `mask_pii` (`logging.py`) para DNIs con puntos, CUITs sin guiones y teléfonos locales argentinos sin falsos positivos, y se mapearon `StorageObjectNotFoundError` (`HTTP 404`) y `StorageError` (`HTTP 503`) en `analyze-damage`. Se aplicó `pipeline(transaction=True)` atómico en `RedisCircuitBreaker` y `deque(maxlen=500)` en `in_memory_dlq`.
  5. **Control planificado fuera de Fase 3 (`HIGH` diferido por plan):** El rate limiting global en Redis (`HTTP 429`, `backend/app/core/rate_limit.py`) permanece asignado a la sub-tarea `6.1` de `docs/PLAN_FASE_2.md`.
- **Resultado implementado y verificado:**
  - `backend/app/services/vlm/orchestrator.py`, `backend/app/services/embeddings.py`, `backend/app/services/__init__.py`, `backend/app/services/vlm/gemini_provider.py`, `backend/app/services/vlm/ollama_provider.py`, `backend/app/core/logging.py`, y tests de regresión en `tests/test_vlm_resilience.py`, `tests/test_vlm_providers.py`, `tests/test_vision_contract.py` y `tests/test_pgvector_fraud.py`.
  - Verificación en vivo en `visio-backend`: `ruff check app tests alembic` sin errores y `pytest -v` completo con `119 passed` (`0 failed`).

### Iteración #17 · Subdivisión Atómica de Fase 4 (`4.1a`–`4.3b`), Motor Puro `Decimal` y Servicio ACID (2026-12-08)

- **Contexto / Sub-tareas:** Sub-tareas `4.1a` y `4.1b` (`PLAN_FASE_2.md`).
- **Decisión humana / ajuste de alcance:** El equipo decidió subdividir las 3 sub-tareas originales de Fase 4 (`4.1`, `4.2`, `4.3`) en **6 sub-tareas atómicas (`4.1a`, `4.1b`, `4.2a`, `4.2b`, `4.3a`, `4.3b`)** para aislar el núcleo matemático puro en `Decimal`, la capa transaccional ACID/`AuditLog`, los endpoints de liquidación vs. analítica FinOps, y la suite unitaria al centavo vs. integración RLS/API.
- **Decisiones técnicas e incidencias resueltas:**
  - **Cero `float` estricto y borde `79.995%`:** Toda la aritmética financiera y porcentual se implementó en `Decimal` (`ROUND_HALF_UP`, `0.01`). En `compute_total_loss_ratio`, si el ratio exacto es `< 80.00%` (ej. `79.995%`) pero su redondeo a 2 decimales daría `80.00`, se fuerza visualización a `79.99` para impedir contradicciones entre el porcentaje mostrado y `es_destruccion_total = False`.
  - **Anti-duplicación y bloqueos `EXC-03` / `EXC-07`:** `compute_deterministic_settlement` agrupa renglones repetidos del taller por `PieceCode` evitando doble pago por baremo, consolida múltiples detecciones por severidad máxima, cruza preexistencias contra `FotoInspeccionPrevia.danos_preexistentes_json`, bloquea mutaciones con `SELECT ... FOR UPDATE`, restringe el rechazo de casos `EXC-03` al rol `GERENTE_ANTIFRAUDE` y genera `erp_payload_json` con `sha256_integrity`.
- **Resultado implementado y verificado:**
  - `backend/app/schemas/settlement.py`, `backend/app/schemas/__init__.py`, `backend/app/services/settlement_engine.py`, `backend/app/services/__init__.py` y handler `SettlementError` en `backend/app/main.py`.
  - Verificación en vivo: 0 ocurrencias de `\bfloat\b`, `ruff check app tests alembic` limpio, `pytest -q` (`119 passed`) y validación ACID sobre los 4 casos demo en PostgreSQL (`#2026-088412`: `$340.000,00`/`$220.000,00`; `#2026-088415`: DT `89.85%`/`$10.000.000,00`; `#2026-088419`: `$290.000,00`/`$140.000,00`; `#2026-088422`: `BLOQUEADA_ANTIFRAUDE`).

### Iteración #18 · Endpoints de Liquidación, Sign-off ERP y Analítica FinOps (`4.2a` y `4.2b`) (2026-12-08)

- **Contexto / Sub-tareas:** Sub-tareas `4.2a` y `4.2b` (`PLAN_FASE_2.md`).
- **Decisiones técnicas y evidencia de silicio:**
  - **Rutas de liquidación (`settlement.py`) y analítica (`analytics.py`):** Se expusieron `POST /v1/claims/{id}/settlement/calculate`, `PATCH /v1/claims/{id}/settlement/adjust`, `POST /v1/claims/{id}/sign-off` y `GET /v1/analytics/finops` bajo `get_tenant_db_session` (RLS activo) y `require_roles(PERITO_AUDITOR, GERENTE_ANTIFRAUDE)` (bloqueando `TALLER` con `HTTP 403`).
  - **Evidencia real capturada en vivo (`http://localhost:8000`):**
    - `docs/evidencia_entrega_2/phase4_settlement_calculate_http200.json`: `#2026-088412` en `74.45 ms` (`X-Request-ID: d2319b6b93054614954343f0bc770c6c`, `$340.000,00` baremo / `$220.000,00` neto / `$1.080.000,00` ahorro).
    - `docs/evidencia_entrega_2/phase4_signoff_erp_http200.json`: ciclo completo `calculate → adjust → sign-off` (`24.67 ms`) verificando las 3 entradas en `audit_logs` y `erp_payload_json` firmado.
    - `docs/evidencia_entrega_2/phase4_analytics_finops_http200.json`: `GET /v1/analytics/finops` (`10.75 ms`, RBAC `401`/`403`/`200`, `$3.385.000,00` ahorro total y `26.04%` ahorro promedio).

### Iteración #19 · Suites al Centavo/Integración y Auditoría Adversarial `red-team-auditor` de Fase 4 (2026-12-08)

- **Contexto / Sub-tareas:** Sub-tareas `4.3a`, `4.3b` y auditoría de cierre de Fase 4 (`PLAN_FASE_2.md`).
- **Suites de prueba iniciales:** Se crearon `tests/test_settlement_engine.py` (`10 passed`, AST/regex cero `float`, Wireframe 2, `79.99%`/`79.995%`/`80.00%`, franquicias, preexistencia, `pgvector` `0.8799`/`0.8800`, SLA Art. 56) y `tests/test_settlement_api.py` (`4 passed`, `AuditLog`, doble sign-off `409`, `EXC-03`/`EXC-07`, RLS `NOSUPERUSER NOBYPASSRLS`, FinOps con Redis caído), alcanzando `133 passed` en `pytest -v`.
- **Hallazgos detectados por `red-team-auditor` y mitigaciones aplicadas:**
  1. **Bypass de exclusiones en ajuste manual (`HIGH`):** `apply_manual_adjustments` permitía asignar horas/montos positivos a piezas `EXCLUIDO_PREEXISTENCIA` o `RECHAZADO_PIEZA_INTACTA` y no preservaba objeciones por cambio de acción cuando `cotizado_ars <= homologado`. Se bloqueó con `SettlementConflictError` (`HTTP 409`) y se restauró la verificación de `accion_cotizada != accion_oficial`.
  2. **Hidratación de liquidaciones seedeadas y orden determinístico CESVI (`HIGH`):** Al ajustar una liquidación seedeada con JSONB resumido, los campos omitidos caían a `0.00`, y `BaremoCesvi` se consultaba sin `ORDER BY`. Se incorporó hidratación determinística desde `DictamenPericialIA` + `PresupuestoTaller` + catálogos y ordenamiento estable (`version_baremo DESC, created_at DESC, id ASC`) con resolución por `(codigo_pieza, severidad_fisica)`.
  3. **Fuga cross-tenant en conteo DLQ de FinOps (`HIGH`):** `analytics.py` leía `LLEN dlq:vlm_failed` global. Se filtró el conteo tanto en Redis (`LRANGE`) como en `in_memory_dlq` estrictamente por `tenant_id`.
  4. **Inyección `"Infinity"`/`"NaN"` en `Decimal` (`MEDIUM`):** `costo_repuesto_oem_ars` sin `allow_inf_nan=False` disparaba `InvalidOperation` (`HTTP 500`). Se agregó `allow_inf_nan=False`, cota `le` y chequeo `is_finite()` en los validadores de `settlement.py` y `analytics.py` (`HTTP 422`).
  5. **SLA Art. 56 en `CONFIRMAR_DESTRUCCION_TOTAL` y consultas SQL (`MEDIUM`):** `analytics.py` mantenía en SLA pendiente los casos DT ya firmados (`LiquidacionOficial.estado = APROBADA_OFICIAL`) y cargaba todos los siniestros en memoria Python. Se migró a agregación SQL + `LEFT JOIN LiquidacionOficial` + `LIMIT 10`. (El rate limiting global `rate_limit.py` permanece diferido a la sub-tarea `6.1` del plan).
  6. **Privacidad `mask_pii()` y observabilidad JSON (`LOW`):** Se aplicó `mask_pii()` a `motivo`/`nota_ajuste` en `AuditLog` y `erp_payload_json`, y se agregaron `claim_id`, `settlement_id`, `audit_log_id`, `decision`, `estado_liquidacion` y `estado_siniestro` a `_STRUCTURED_FIELDS` en `core/logging.py`.
- **Verificación final en `visio-backend`:** `ruff check app tests alembic` limpio, `pytest -v` completo con `135 passed` (`0 failed`, incluyendo regresión concurrente `asyncio.gather` para `SELECT ... FOR UPDATE`), `GET /v1/health` → `HTTP 200` y los 4 casos demo intactos en PostgreSQL.

### Iteración #20 · Subdivisión Atómica de Fase 5, Wireframes 1/2, Nielsen y Pulido Visual E2E (2026-12-08)

- **Contexto / Sub-tareas:** Sub-tareas `5.1a` a `5.5` (`PLAN_FASE_2.md`).
- **Decisión humana / ajuste de alcance:** Siguiendo la directiva explícita de entregar **1 pantalla o funcionalidad por tarea y commit**, las 4 sub-tareas iniciales de Fase 5 se desdoblaron en **11 commits atómicos (`5.1a` → `5.5`, más `fix(ui)` de pulido visual)**: fundación JWT/contratos/`ErrorAlert` (`5.1a`), `LoginPage` (`5.1b`), `ClaimsListPage` (`5.1c`), compresor WebP cliente (`5.2a`), `GuidedCamera` (`5.2b`), `MobileCapturePage` (`5.2c`), `DamageCanvas` (`5.3a`), `OnboardingCompare` (`5.3b`), `CesviAuditPanel` + `AdjusterConsolePage` (`5.3c`), `FinOpsDashboardPage` (`5.4`) y auditoría E2E (`5.5`).
- **Decisiones técnicas e incidencias resueltas:**
  - **Cero `float` en contratos financieros y prevención de 404 en consola para fotos seedeadas:** Todos los importes `Decimal` serializados por Pydantic v2 se tiparon como `string` en `domain.ts` con formateo directo sin aritmética flotante en UI. Además, como los 4 siniestros seedeados utilizan hashes sintéticos repetitivos (`aaaa...a`..`dddd...d`) sin binario en MinIO, `isSyntheticSeedPhotoHash` renderiza el esquema técnico SVG 1:1 de `DamageCanvas` sin disparar peticiones `404` a `/evidence/.../image`, garantizando **0 errores en consola** mientras preserva descarga autenticada vía `Blob` + `URL.createObjectURL` para capturas reales.
  - **Estándares Modern Web Guidance (`<dialog>`, `@container`, `autocomplete`):** Se implementaron modales nativos `<dialog>` con `showModal()`, `overscroll-behavior: contain`, `autoFocus` en la acción segura (`Cancelar`), formularios de login con `autocomplete="username"` / `"current-password"`, y tablas responsivas con `.table-wrapper` y `@container`.
  - **Hallazgos visuales corregidos tras inspección de capturas E2E:** Al revisar las 5 capturas generadas por el subagente `browser` en `1440×900` y `390×844`, se detectaron 3 mejoras concretas corregidas en `fix(ui)`: (1) bajar el `@container` de `.responsive-table` de `640px` a `480px` para que la tabla *Desglose por Tier VLM* mantenga sus 5 columnas horizontales en desktop; (2) hacer el lienzo de `DamageCanvas` cuadrado `1:1` (`aspect-square`, etiquetas SVG `fontSize="21"`) para evitar distorsión de aspecto y mejorar legibilidad de `Box 1` / `Box 2`; y (3) compactar la barra de navegación móvil en `AppShell` (`overflow-x-auto`) para encuadrar simultáneamente el visor WebP y la tarjeta `Validación Edge` dentro de `390×844`.
- **Verificación en vivo y evidencia de silicio:**
  - `npm run typecheck` y `npm run build` (`vite build`) limpios.
  - Auditoría E2E en `http://localhost:5173` (`1440×900` y `390×844`): compresión WebP cliente `2.09 MB → 30.9 KB` (`-99%`, Laplaciano `882.7 > 100`), bloqueo local ante foto borrosa (`Lapl. 0.4 ≤ 100`), recorrido 1:1 del caso `#2026-088412` (`$1.420.000` vs. `$340.000`, neto `$220.000`), `0` errores de consola, `0` errores CORS y `0` desborde horizontal.
  - Evidencias guardadas en `docs/evidencia_entrega_2/`: `phase5_login_desktop.png`, `phase5_bandeja_sla_desktop.png`, `phase5_consola_perito_wf2.png`, `phase5_finops_dashboard.png`, `phase5_captura_movil_wf1.png` y `phase5_nielsen_audit.md`.

### Iteración #21 · Ajustes para Ollama Local (`local_ollama`) y Cambio Técnico a Gemini Cloud (`gemini-3-flash-preview`) (2026-12-09)

- **Contexto / Sub-tarea:** Post-Fase 5 · Pruebas en vivo de inferencia local vs. nube bajo el patrón Strategy `"Local-Ready"`.
- **Ajustes realizados para operar con Ollama local (`local_ollama`):**
  - Para validar la ejecución real on-premise desde el contenedor Docker contra Ollama corriendo en el host, se configuró `OLLAMA_BASE_URL=http://host.docker.internal:11434` y `OLLAMA_MODEL=qwen2.5vl:7b`, se ampliaron los timeouts de inferencia (`VLM_CONNECT_TIMEOUT_MS=5000`, `VLM_READ_TIMEOUT_MS=20000`) y se incorporó la inyección del manifiesto multifoto en `backend/app/services/vlm/ollama_provider.py`.
- **Cambio técnico a Gemini Cloud (`LLM_BACKEND=gemini`):**
  - Tras ejecutar pruebas reales con `local_ollama`, se decidió conmutar el entorno activo a **Gemini Cloud** (`LLM_BACKEND=gemini`) operando con **`gemini-3-flash-preview`** (`GEMINI_MODEL_TIER1` y `GEMINI_MODEL_TIER2`, verificado en vivo en PostgreSQL sobre `dictamenes_periciales_ia` con respuestas reales de `5.612–6.886 ms` y `6.400–6.800` tokens) por **motivos técnicos** concretos: elevada latencia de inferencia multimodal en local, consumo de memoria/cómputo en el host y mayor estabilidad de Gemini 3 en la adherencia al esquema JSON estructurado y localización espacial.
  - La conmutación se realizó exclusivamente por configuración (`LLM_BACKEND=gemini`) sin modificar una sola línea del motor determinístico ni de los contratos Pydantic, comprobando en práctica el patrón Strategy `"Local-Ready"`.
  - Asimismo, se mantuvo alineada la referencia a **`gemini-3-flash-preview`** en `.env.example`, `backend/app/core/config.py`, `backend/app/services/vlm/gemini_provider.py`, `backend/app/seeds/seed_data.py`, `frontend/src/types/domain.ts`, suites de pruebas (`test_vision_contract.py`, `test_vlm_providers.py`, `test_vlm_resilience.py`) y manuales/skills (`docs/PLAN_FASE_2.md`, `docs/Expediente_Completo_VisioPeritaje_IA.md` y `.agents/skills/visio-vlm-local-ready/SKILL.md`).

### Iteración #22 · Reclamo Humano sobre Bounding Boxes Multifoto y Corrección de Estado `isAnalyzing` (2026-12-09)

- **Contexto / Sub-tarea:** Post-Fase 5 · Pruebas reales multifoto en consola del perito (`49daa36` y `67ecfa8`).
- **Reclamo humano e incidencia detectada:**
  - Durante pruebas en vivo con múltiples fotografías reales de un mismo siniestro, el equipo humano reclamó que los *bounding boxes* no quedaban estrictamente asociados a la fotografía correspondiente: aparecían cajas superpuestas o desalineadas sobre tomas donde el daño no correspondía, y el indicador `isAnalyzing` podía quedar desincronizado tras finalizar el análisis VLM en la consola del perito.
- **Corrección implementada de punta a punta:**
  - Se incorporó un manifiesto explícito de fotografías con `foto_siniestro_id` y ángulo en backend (`base.py`, `sanitizer.py`, `gemini_provider.py`, `ollama_provider.py`, `mock_provider.py`, `orchestrator.py`).
  - Se restringió el campo `foto_siniestro_id` en el `responseSchema` de Gemini mediante `enum` obligatorio con los UUIDs reales adjuntos, más normalización/validación determinística y fallback por afinidad anatómica (`resolve_foto_id_for_piece`) en `parse_vlm_perception`.
  - En `frontend/src/components/DamageCanvas.tsx` se filtró estrictamente el renderizado de *bounding boxes* según la fotografía seleccionada y se reforzó la suite de regresión en `backend/tests/test_vision_contract.py` y `backend/tests/test_vlm_providers.py`.
  - En `frontend/src/pages/AdjusterConsolePage.tsx` (`67ecfa8`) se desacoplaron `loadControllerRef` y `analyzeControllerRef` para evitar que la recarga posterior abortara el restablecimiento del estado `isAnalyzing`.

### Iteración #23 · Corrección Humana de Siluetas de Captura Guiada (SVG → PNG AR HUD) y Rebuild Docker (2026-12-09)

- **Contexto / Sub-tarea:** Post-Fase 5 · Mejora visual del asistente móvil guiado (`GuidedCamera`, Wireframe 1, `1053e61`).
- **Reclamo humano y pivote técnico (`SVG` → `PNG`):**
  - El usuario aportó una referencia visual de HUD AR (`derecha.webp`) con silueta redondeada y realista de un sedán moderno sobre fondo negro puro, rechazó la primera aproximación de siluetas SVG trazadas por código por resultar geométricas y poco realistas, e instruyó migrar a guías PNG redondeadas fieles al estilo de la referencia.
  - Se convirtió directamente la referencia del usuario a `frontend/src/assets/guides/lateral_der.png` y se generaron los 5 ángulos restantes (`frontal.png`, `lateral_izq.png`, `detalle_dano.png`, `tablero_km.png` y `trasera.png`) respetando la misma plantilla AR HUD (halo cian exterior, trazado técnico blanco, esquineros blancos/cian y etiquetas en español), inspeccionándolos visualmente y normalizándolos a `1200×900` (4:3).
- **Resultado implementado, diagnóstico Docker y verificación:**
  - Se creó `frontend/src/components/VehicleSilhouetteOverlay.tsx` con importaciones estáticas de Vite para los 6 PNG y se integró en `frontend/src/components/GuidedCamera.tsx` dentro de un visor `aspect-[4/3]` en negro puro (`bg-black p-0`), eliminando el componente inline `StepVehicleSilhouette`.
  - **Diagnóstico de imagen Docker sin bind mount:** Al reiniciar los contenedores y limpiar la caché del navegador seguían apareciendo los SVG anteriores porque `frontend/Dockerfile` empaqueta el código con `COPY . .` sin volumen montado en `docker-compose.yml`. Se diagnosticó vía `docker exec` sobre `/app/src` y se resolvió reconstruyendo y recreando el servicio con `docker compose up -d --build --force-recreate frontend`.
  - **Verificación en vivo:** `npm run typecheck` y `npm run build` limpios (los 6 PNG empaquetados en `dist/assets/`), y comprobación dentro del contenedor `visio-frontend` de los 6 archivos en `/app/src/assets/guides/`, la referencia a `VehicleSilhouetteOverlay` en `GuidedCamera.tsx` y Vite `v6.4.6` activo en `http://localhost:5173/`.

### Iteración #24 · Rediseño UX Integral contra Sobrecarga Informativa y Separación Operativo/Técnico (2026-12-09)

- **Contexto / Sub-tarea:** Post-Fase 5 · Simplificación visual integral de la SPA (`AppShell` + las 5 vistas, `502ade1`).
- **Reclamo humano y decisiones de diseño acordadas:**
  - El equipo humano detectó demasiada información simultánea en pantalla (header de 2 filas + sidebar fijo de `256px`, jerga de arquitectura en pantallas operativas, listas de piezas duplicadas en Consola Perito y exceso de tarjetas/tablas apiladas en Bandeja, Captura y FinOps).
  - Tras auditar las 5 capturas de Fase 5, se acordaron 3 decisiones estructurales: (1) rediseñar toda la aplicación (`AppShell` + las 5 vistas); (2) reemplazar la navegación pesada por un header sticky de 1 fila (`52px`), sidebar colapsable solo-íconos por defecto (`w-16` ↔ `w-56` persistido en `localStorage`) y menú móvil con `popover="auto"` nativo; y (3) separar estrictamente las vistas operativas (100% lenguaje asegurador argentino sin jerga técnica ni `SHA-256`, `Lapl.`, `ELA`, tokens o códigos `EXC-xx`) de las vistas técnicas (`FinOps` y `Sistema`), apoyándose en patrones de **Modern Web Guidance** (`role="tablist"` WCAG 1.4.1, `<details>`/`<summary>` nativos y Popover API).
- **Resultado implementado:**
  - `frontend/src/index.css`: reglas `.ui-tablist`/`.ui-tab`, `.ui-details` y `.mobile-nav-popover` con fallbacks seguros.
  - `AppShell.tsx` + `App.tsx`: header compacto de `52px`, sidebar colapsable por defecto (`visio_sidebar_expanded`), botón `Reverificar` trasladado a `SystemHealthPage` y eliminación del badge VLM global y footer repetitivo.
  - Vistas operativas limpias: `LoginPage` sin recuadro de arquitectura y accesos demo en 2 líneas; `ClaimsListPage` con 4 *Stat-Tabs* clicables (fusionando KPIs y filtros) y tabla de 5 columnas; `MobileCapturePage` + `GuidedCamera` convertidos a Wizard de 3 pasos (`Expediente` → `Fotos` → `Envío`) con `"Herramientas de prueba"` dentro de `<details>`; `AdjusterConsolePage` + `DamageCanvas` + `OnboardingCompare` + `CesviAuditPanel` con 1 sola barra contextual superior, 2 pestañas (`Evidencia` | `Póliza y Fraude`), eliminación de la lista duplicada de piezas/pie forense y filas CESVI expandibles sincronizadas con los bounding boxes SVG.
  - Vistas técnicas organizadas: `FinOpsDashboardPage` en 4 KPIs ejecutivos + 3 pestañas (`Costos y VLM`, `Antifraude y Riesgos`, `SLA Art. 56`), y `SystemHealthPage` con `"Invariantes arquitectónicos activos (3)"` cerrado por defecto en `<details>`.
- **Incidencia Docker y verificación en vivo:**
  - En la primera auditoría del subagente `browser`, `visio-frontend` servía el bundle anterior al no tener bind mount en `docker-compose.yml`; se reconstruyó con `docker compose up -d --build frontend`.
  - Verificación tras el rebuild: `npm run build` (`tsc -b && vite build`) sin errores, auditoría E2E en `http://localhost:5173` en **desktop `1440×900`** y **móvil `390×844`** con **0 errores de consola** y **0 errores CORS/HTTP**, actualizando las 5 capturas de `docs/evidencia_entrega_2/`.

### Iteración #25 · Pulido UX de Navegación, Sidebar Animado y Drawer Lateral Móvil (2026-12-10)

- **Contexto / Sub-tarea:** Post-Fase 5 · Ajustes de usabilidad y navegación tras revisión interactiva en vivo (`b767510`).
- **Ajustes solicitados por el equipo humano y decisiones implementadas:**
  1. **Flujo `"Nueva auditoría"` por defecto en Paso 1 (`Nuevo siniestro`):** se renombró `"Captura"` / `"Captura móvil"` a `"Nueva auditoría"` en `AppShell.tsx` y `MobileCapturePage.tsx`, y se desacopló `captureClaimId` + `captureSessionKey` + `handleNavigate` en `App.tsx` para iniciar siempre en el paso `1. Expediente` en modo `Nuevo siniestro` al entrar desde la navegación principal, sin alterar `selectedClaimId` de `AdjusterConsolePage` ni el acceso directo al Paso 2 al cargar fotos sobre un expediente existente.
  2. **Logo del navbar navegable:** se convirtió el bloque `"VisioPeritaje IA"` de `AppShell.tsx` en botón interactivo con `cursor-pointer` que redirige al menú principal de `Siniestros` (`claims-inbox`).
  3. **Toggle del sidebar integrado y animación simétrica:** se trasladó el botón de expandir/colapsar desde el header hacia la cabecera interna del `<aside>`, manteniendo geometría fija (`w-full gap-2.5 px-[13px]`) y etiquetas/candados montados con transición simétrica (`duration-200 ease-in-out`, `overflow-hidden` y opacidad `opacity-100` ↔ `opacity-0`) para evitar el cierre abrupto y el salto horizontal de íconos.
  4. **Drawer lateral móvil:** se reemplazó el popover superior por un drawer lateral deslizable desde el costado izquierdo basado en `<dialog>` + CSS `scroll-snap` + `--drawer-backdrop` con fallbacks JS (patrón `navigation-drawer` de **Modern Web Guidance**), incorporando botón explícito de cierre (`X` con `autoFocus`), deslizamiento lateral, toque fuera del panel, tecla `Escape` y cierre automático al pasar a vista desktop (`>= 1024px`).
- **Verificación en vivo:**
  - `npm run typecheck` (`tsc --noEmit`) y `npm run build` (`tsc -b && vite build`) sin errores.
  - Rebuild de `visio-frontend` mediante `docker compose up -d --build frontend` y comprobación HTTP `200` en `http://localhost:5173` y `http://localhost:8000/v1/health`.

### Iteración #26 · Padrón de Vehículos/Pólizas, Catálogo OEM Automático y Alta Rápida (2026-12-12)

- **Contexto / Sub-tarea:** Post-Fase 5 · Alta y consulta de vehículos asegurados con póliza vigente y catálogo OEM automático (`5e19441`).
- **Cambios y decisiones implementadas:**
  1. **API `/v1/vehicles` y contratos Pydantic v2:** `backend/app/schemas/vehicle.py`, `backend/app/schemas/__init__.py`, `backend/app/api/v1/vehicles.py` y `backend/app/api/v1/router.py` — `GET /v1/vehicles` multi-tenant (RLS) para los 3 roles y `POST /v1/vehicles` restringido por RBAC a `PERITO_AUDITOR` (`403` para el resto), con unicidad por tenant (`409` en VIN, patente o número de póliza), cuantización `Decimal("0.01")` (`ROUND_HALF_UP`) y autogeneración atómica de los 12 repuestos en `catalogo_repuestos_vin` para `vin[:8]` según segmento (`HATCHBACK`, `SEDAN`, `PICKUP_SUV`) sin sobrescribir prefijos existentes.
  2. **Modal reutilizable y pantalla dedicada `Vehículos`:** `frontend/src/components/VehicleCreateModal.tsx` (basado en `<dialog>` nativo + `<form>` accesible siguiendo Modern Web Guidance), `frontend/src/pages/VehiclesPage.tsx` (KPIs, búsqueda, filtro por estado de póliza y acción directa `Nuevo siniestro`), e integración en `AppShell.tsx`, `App.tsx`, `types/domain.ts` y `api/client.ts`.
  3. **Alta rápida en `Nueva auditoría`:** `frontend/src/pages/MobileCapturePage.tsx` reemplazó `DEMO_VEHICLES` hardcodeado por `GET /v1/vehicles?only_vigente=true` e incorporó el botón `+ Nuevo vehículo` (para `PERITO_AUDITOR`) que abre el modal y deja la unidad recién creada preseleccionada.
  4. **Suite de pruebas backend:** `backend/tests/test_vehicles.py` cubriendo lectura multi-rol, RBAC `401`/`403`, generación de 12 repuestos OEM, conflictos `409`, integración inmediata con `POST /v1/claims` y aislamiento multi-tenant RLS.
- **Incidencias resueltas / intervención humana:**
  - El equipo humano detectó que el sistema no ofrecía alta de vehículos desde la interfaz y definió implementar tanto la pantalla dedicada `Vehículos` como el botón `+ Nuevo vehículo` dentro de `Nueva auditoría`, restringiendo el alta a `PERITO_AUDITOR` y completando el catálogo OEM por segmento para evitar fallos en liquidación CESVI.
  - Durante el lint inicial en contenedor, `ruff` reportó 2 líneas > 100 caracteres (`E501`) en `backend/tests/test_vehicles.py`, corregidas antes del rebuild final de `visio-backend`.
- **Verificación:**
  - Frontend: `npm run typecheck` y `npm run build` (`tsc -b && vite build`) finalizados con código `0`.
  - Docker: `docker compose up -d --build backend frontend` exitoso y `GET http://localhost:8000/v1/health` en contenedor devolvió `{"status":"ok", "postgres":true, "postgres_pgvector":true, "redis":true}`.
  - Backend: `docker compose exec -T backend ruff check app tests` (`All checks passed!`) y `docker compose exec -T backend python -m pytest tests/test_vehicles.py tests/test_claims.py tests/test_auth.py` (`12 passed in 8.18s`).
  - UI en vivo (`http://localhost:5173`): verificado con navegador autenticado como `perito@visioperitaje.ar` en `Vehículos` (4 unidades y 4 KPIs), apertura/cierre de `VehicleCreateModal` y carga dinámica del selector + botón `+ Nuevo vehículo` en `Nueva auditoría`, con 0 errores de consola y 0 errores HTTP `4xx`/`5xx`.

### Iteración #27 · Carga y Visor de Fotos de Inspección Previa en Alta de Póliza (2026-12-12)

- **Contexto / Sub-tarea:** Sub-tarea `6.1` (`PLAN_FASE_2.md`).
- **Cambios implementados:**
  1. **Backend (`/v1/vehicles/{vehicle_id}/onboarding-photos`):** `build_onboarding_webp_object_key` en `storage.py`, contratos Pydantic en `schemas/claim.py` y `schemas/vehicle.py`, endpoints `GET/POST /v1/vehicles/{vehicle_id}/onboarding-photos` (RBAC `PERITO_AUDITOR`, barrera forense CPU `process_image_async` a costo USD 0, normalización WebP `1024x1024`, registro de piezas preexistentes y traza en `AuditLog`) y `GET .../image` con validación `SHA-256`.
  2. **Frontend:** `VehicleCreateModal.tsx` (carga opcional con compresión cliente `compressAndValidateImage` y selección de piezas preexistentes), nuevo modal nativo `<dialog>` `VehicleOnboardingPhotosModal.tsx` accesible desde `VehiclesPage.tsx` (botón `Fotos alta` y badge de conteo) y visor autenticado por Blob en `OnboardingCompare.tsx` con fallback limpio para hashes sintéticos seedeados.
- **Incidencias resueltas:** En las primeras pruebas de integración en contenedor se corrigió la firma del método forense (`process_image_async` en lugar de `analyze_image`) y los argumentos posicionales de `storage.put_webp`, además de alinear el nombre `compressAndValidateImage` en el cliente TypeScript.
- **Verificación:** `docker compose exec -T backend ruff check app tests` (`All checks passed!`), `pytest tests/test_vehicles.py tests/test_claims.py -v` (`8 passed`) y `npm run typecheck && npm run build` en `frontend/` verde.

### Iteración #28 · Absolución Auditada de Falsos Positivos Antifraude `EXC-03` (2026-12-12)

- **Contexto / Sub-tarea:** Sub-tarea `6.2` (`PLAN_FASE_2.md`).
- **Cambios implementados:**
  1. **Backend:** `FraudClearRequest` (`motivo` >= 20 chars) en `schemas/settlement.py`, `fraude_desestimado` en `ClaimDetailResponse` (`schemas/claim.py` y `api/v1/claims.py`), motor puro + ACID `clear_fraud_block_with_audit` y `_is_fraud_cleared_for_claim` en `services/settlement_engine.py` (sin `float`), y endpoint `POST /v1/claims/{claim_id}/fraud/clear` restringido a `GERENTE_ANTIFRAUDE` en `api/v1/settlement.py`. Al desestimar un falso positivo, se conserva intacta la evidencia histórica `pgvector` (`twin_claim_id`, `max_cosine_similarity`, `duplicate_detected`), se registra `AuditLog(accion="ANTIFRAUD_FALSE_POSITIVE_CLEARED")`, se recalcula la liquidación CESVI y se habilita la aprobación posterior sin que un recálculo vuelva a bloquear el mismo dictamen.
  2. **Frontend:** `clearClaimFraudBlock` en `client.ts`, 3 estados en `OnboardingCompare.tsx` (bloqueo activo, coincidencia revisada/desestimada y original), botón `"Desestimar falso positivo"` + modal `<dialog>` nativo en `CesviAuditPanel.tsx` y coordinación desde `AdjusterConsolePage.tsx`.
- **Incidencias resueltas:** El caso seedeado `#2026-088412` (`CASE_1_ID`) figuraba en estado `RECHAZADO` en la base Docker local por pruebas manuales previas; se restauró su estado canónico seedeado para validar la regresión completa.
- **Verificación:** `docker compose exec -T backend ruff check app tests` (`All checks passed!`), `pytest tests/test_settlement_engine.py tests/test_settlement_api.py -v` (`18 passed`) y `npm run typecheck && npm run build` verde.

### Iteración #29 · Timeline Visual de Auditoría (`AuditLog`) en Consola del Perito (2026-12-12)

- **Contexto / Sub-tarea:** Sub-tarea `6.3` (`PLAN_FASE_2.md`).
- **Cambios implementados:**
  1. **Backend:** `ClaimAuditLogItemResponse` y `ClaimAuditLogListResponse` en `schemas/settlement.py`, endpoint `GET /v1/claims/{claim_id}/audit-logs` en `api/v1/settlement.py` (RBAC `PERITO_AUDITOR`/`GERENTE_ANTIFRAUDE`, `403` para `TALLER`, aislamiento multi-tenant RLS `404` y outer join con `User` ordenado cronológicamente descendente) y test `test_claim_audit_logs_endpoint_timeline_rbac_and_rls` en `tests/test_settlement_api.py`.
  2. **Frontend:** `listClaimAuditLogs` en `client.ts`, mapa `AUDIT_ACTION_LABELS` en `domain.ts`, nuevo componente `AuditTimelinePanel.tsx` (lista cronológica `<ol>` con `AbortController`, íconos por acción, usuario/rol y comparativo JSON anterior/nuevo en `<details>`) e integración como 3ª pestaña `Auditoría` en `AdjusterConsolePage.tsx` (oculta para `TALLER`, refresco automático tras cálculo/ajuste/absolución/sign-off).
- **Verificación integral (6.1 + 6.2 + 6.3):**
  - `cd frontend && npm run typecheck && npm run build` exitoso (`tsc --noEmit` + `vite build`).
  - `docker compose up -d --build backend frontend` exitoso y `GET http://localhost:8000/v1/health` → `200 OK` (`postgres_pgvector: true`, `redis: true`).
  - `docker compose exec -T backend ruff check app tests alembic` (`All checks passed!`) y suite completa `python -m pytest -v` con `146 passed` tras reiniciar el esquema local con Alembic y seed limpio (`4` siniestros, `36` OEM).

### Iteración #30 · ABM Administrativo de Baremo CESVI (con Importación Excel Oficial), Catálogo OEM por VIN y Usuarios (2026-12-14)

- **Contexto / Sub-tarea:** Sub-tarea `6.9` (`PLAN_FASE_2.md`) + requerimiento explícito de carga de Excel oficial de Baremo CESVI por `GERENTE_ANTIFRAUDE`.
- **Cambios implementados:**
  1. **Backend (`/v1/admin` + Excel CESVI):** Se incorporó `openpyxl>=3.1.5,<4.0.0` en `backend/pyproject.toml`; contratos Pydantic v2 estrictos (`extra="forbid"`, `Decimal` cuantizado a 2 decimales con `ROUND_HALF_UP`, cero `float`) en `backend/app/schemas/admin.py` (`schemas/__init__.py`); servicio `backend/app/services/baremo_excel.py` para descargar libro `.xlsx` oficial vigente (`Baremo_CESVI` + `Catalogo_Referencia`) y validar/parsear archivos `.xlsx` por fila y columna sin uso de punto flotante; y router `backend/app/api/v1/admin.py` registrado en `router.py` con endpoints CRUD para Baremo CESVI (`GET/POST/PATCH`, `POST /bulk-tariffs`, `GET /template-xlsx`, `POST /import-excel` exclusivo `GERENTE_ANTIFRAUDE`), Catálogo OEM por VIN (`GET/POST/PATCH`) y Usuarios (`GET/POST/PATCH` exclusivo `GERENTE_ANTIFRAUDE`, impidiendo auto-desactivación/degradación y registrando todo en `AuditLog` sin exponer claves ni hashes). Además se actualizó `http_exception_handler` en `backend/app/main.py` para preservar `details` estructurados dentro de `ApiErrorEnvelope`.
  2. **Frontend (`AdminCatalogPage.tsx`):** Tipos espejo en `frontend/src/types/domain.ts`, funciones tipadas (incluyendo descarga autenticada Blob `.xlsx` y upload `FormData`) en `frontend/src/api/client.ts`, nueva vista `Catálogos` integrada en `AppShell.tsx` y `App.tsx`, y pantalla `frontend/src/pages/AdminCatalogPage.tsx` con pestañas accesibles (`Baremo CESVI`, `Repuestos OEM`, `Usuarios`), tarjeta dedicada para importar `.xlsx` y descargar plantilla oficial CESVI, y modales `<dialog>` nativos siguiendo Modern Web Guidance (`tabs`, `dialog`, `responsive-table`).
- **Incidencias resueltas:**
  - La prueba AST de cero `float` detectó inicialmente el comentario `sin float` en `baremo_excel.py`; se redactó sin el token y se ajustó el nombre de tabla `detecciones_pieza_ia`, `relato_denuncia` y columnas de `DictamenPericialIA`/`DeteccionPiezaIA` en los fixtures de `tests/test_admin_catalogs.py`, además de unificar el envelope `error.details` en `main.py` para errores `HTTP 422` por fila/columna de Excel.
- **Verificación integral:**
  - Frontend: `cd frontend; npm run typecheck; npm run build` (`tsc --noEmit` + `vite build`, código `0`).
  - Docker & Healthcheck: `docker compose up -d --build backend frontend` y `GET http://localhost:8000/v1/health` → `200 OK` (`postgres: true`, `postgres_pgvector: true`, `redis: true`).
  - Backend Lint & Tests: `docker compose exec -T backend ruff check app tests alembic` (`All checks passed!`) y suite completa `docker compose exec -T backend python -m pytest -v` (`150 passed in 32.89s`, incluyendo los 4 tests nuevos de `tests/test_admin_catalogs.py` y `test_seed.py`).

### Iteración #31 · Extracción OCR / Parseo Estructurado de Presupuestos (PDF / Foto) Protegida contra OWASP LLM01 (2026-12-14)

- **Contexto / Sub-tarea:** Sub-tarea `6.6` (`PLAN_FASE_2.md`).
- **Cambios implementados:**
  1. **Backend (`POST /v1/claims/budgets/parse-document` + `budget_ocr.py`):** Se incorporó `"pypdf>=5.0.0,<7.0.0"` en `backend/pyproject.toml`; se añadieron `ParsedBudgetDraftItem` y `ParsedBudgetDraftResponse` en `backend/app/schemas/claim.py` (`schemas/__init__.py`) con `extra="forbid"` y `Decimal` cuantizado a 2 decimales; se creó `backend/app/services/budget_ocr.py` (cero `float`) validando magic bytes (PDF/JPEG/PNG/WebP, límite 10 MB), sanitizando el texto extraído mediante `sanitize_untrusted_text(..., source="budget_document_ocr")` con encapsulamiento `<untrusted_document_text>` (OWASP LLM01) + enmascaramiento PII (Ley 25.326), y conmutando entre `mock`, `gemini` (REST Structured Outputs) y `local_ollama` (`/api/chat`); y se expuso `POST /v1/claims/budgets/parse-document` en `backend/app/api/v1/claims.py` (RBAC `TALLER` y `PERITO_AUDITOR`).
  2. **Frontend (`MobileCapturePage.tsx`):** Tipos `ParsedBudgetDraftItem`/`ParsedBudgetDraftResponse` en `frontend/src/types/domain.ts`, helper `parseBudgetDocument` en `frontend/src/api/client.ts` y botón *"Importar desde PDF/Foto"* cancelable con `AbortController` dentro del bloque `Presupuesto del taller` en `MobileCapturePage.tsx`, presentando un panel de confirmación humana previa (alerta ante `prompt_injection_detected`, advertencias y desglose en `Decimal`/ARS) antes de poblar los campos editables.
- **Incidencias resueltas:**
  - Durante las pruebas de PDF con `LLM_BACKEND=mock`, se verificó que `mask_pii` redactaba el CUIT antes de la inferencia (lo cual refuerza Ley 25.326) y se ajustó `_PRESUPUESTO_NUM_RE` para reconocer la abreviatura `Presupuesto Nro:` además de `N°`.
- **Verificación integral:**
  - Frontend: `cd frontend; npm run typecheck; npm run build` (`tsc --noEmit` + `vite build`, código `0`).
  - Docker & Healthcheck: `docker compose up -d --build backend frontend` y `GET http://localhost:8000/v1/health` → `200 OK` (`postgres: true`, `postgres_pgvector: true`, `redis: true`).
  - Backend Lint & Tests: `docker compose exec -T backend ruff check app tests alembic` (`All checks passed!`) y suite completa `docker compose exec -T backend python -m pytest -v` (`154 passed in 31.48s`, incluyendo los 4 tests nuevos de `tests/test_budget_ocr.py` y `test_seed.py`).

### Iteración #32 · Pulido RBAC 1:1 en Navegación y Vistas por Rol (2026-12-14)

- **Contexto / Sub-tarea:** Sub-tarea `6.4` (`PLAN_FASE_2.md`).
- **Cambios implementados:**
  - `AppShell.tsx` y `App.tsx`: reemplazo de `restrictedForTaller` por lista explícita `allowedRoles` en `NAV_ITEMS` (ocultando `Nueva auditoría` para `GERENTE_ANTIFRAUDE`, y `FinOps` / `Catálogos` para `TALLER`), adaptación de etiquetas (`Seguimiento` y `Nuevo siniestro` para `TALLER`), badges diferenciados por rol en cabecera y redirección automática de vistas restringidas al cambiar de rol/sesión.
  - `ClaimsListPage.tsx`, `VehiclesPage.tsx`, `AdjusterConsolePage.tsx` y `CesviAuditPanel.tsx`: subtítulos y badges por rol, acción `"Ver seguimiento"` para `TALLER`, ocultamiento completo de la botonera de decisión CESVI/ERP para talleres y etiquetas claras de solo lectura según rol.
- **Verificación:** `cd frontend; npm run typecheck; npm run build` (`tsc --noEmit` + `vite build`, código `0`).

### Iteración #33 · Ampliaciones de Presupuesto de Taller y Vista de Resolución (2026-12-14)

- **Contexto / Sub-tarea:** Sub-tarea `6.5` (`PLAN_FASE_2.md`).
- **Cambios implementados:**
  1. **Backend (`POST /v1/claims/{claim_id}/budgets`):** Se añadió en `backend/app/api/v1/claims.py` el endpoint versionado de ampliaciones (`status_code=201`, RBAC `TALLER` propietario y `PERITO_AUDITOR`, `HTTP 403` para siniestros ajenos o `GERENTE_ANTIFRAUDE`, `HTTP 409` en estados cerrados/bloqueados `_BUDGET_SUPPLEMENT_BLOCKED_STATES`), suma determinística en `Decimal` (`ROUND_HALF_UP`) sobre `PresupuestoTaller` / `ItemPresupuestoTaller`, y registro inmutable `AuditLog(accion="BUDGET_SUPPLEMENT_CREATED")`, conservando la selección de la versión más reciente en `settlement_engine.py`.
  2. **Frontend (`AdjusterConsolePage.tsx` + `CesviAuditPanel.tsx`):** Se agregó `createClaimBudgetSupplement` en `frontend/src/api/client.ts` y `BUDGET_SUPPLEMENT_CREATED` en `frontend/src/types/domain.ts`, comparativa multi-versión (`vN` vs `v1` y delta + badge `EXC-06`), modal `<dialog>` nativo (`"Cargar ampliación"`) y panel claro de estado y motivo de resolución oficial visible para el rol `TALLER`.
- **Verificación integral:**
  - Frontend: `cd frontend; npm run typecheck; npm run build` (`tsc --noEmit` + `vite build`, código `0`).
  - Docker & Healthcheck: `docker compose up -d --build backend frontend` y `GET http://localhost:8000/v1/health` → `200 OK` (`postgres: true`, `postgres_pgvector: true`, `redis: true`).
  - Backend Lint & Tests: `docker compose exec -T backend ruff check app tests alembic` (`All checks passed!`) y suite completa `docker compose exec -T backend python -m pytest -v` (`155 passed in 33.20s`, incluyendo `tests/test_budget_supplements.py` y `test_seed.py`).

### Iteración #34 · Exportación PDF de Dictamen Pericial y Orden de Reparación (2026-12-14)

- **Contexto / Sub-tarea:** Sub-tarea `6.7` (`PLAN_FASE_2.md`).
- **Cambios implementados:**
  1. **Backend (`fpdf2` + `pdf_export.py` + `GET /v1/claims/{claim_id}/settlement/export-pdf`):** Se incorporó `"fpdf2>=2.8.0,<3.0.0"` en `backend/pyproject.toml`; se implementó `backend/app/services/pdf_export.py` libre de punto flotante (`Decimal` formateado ARS, saneamiento Latin-1 estricto, modos `DICTAMEN_PERICIAL` con desglose completo CESVI vs. Taller y `ORDEN_REPARACION` para taller homologado incluyendo `sha256_integrity` del payload ERP); y se agregó `GET /v1/claims/{claim_id}/settlement/export-pdf` en `backend/app/api/v1/settlement.py` con RBAC por rol/propiedad y bloqueo `403` para `TALLER` si la liquidación no está en `APROBADA_OFICIAL`.
  2. **Frontend (`client.ts` + `CesviAuditPanel.tsx`):** Se agregó `downloadSettlementPdf` en `frontend/src/api/client.ts` y botón condicional (`"Dictamen PDF"` para Perito/Gerencia Antifraude cuando existe liquidación, y `"Orden de reparación PDF"` para `TALLER` una vez aprobada oficialmente).
- **Verificación integral:**
  - Frontend: `cd frontend; npm run typecheck; npm run build` (`tsc --noEmit` + `vite build`, código `0`).
  - Docker & Healthcheck: `docker compose up -d --build backend frontend` y `GET http://localhost:8000/v1/health` → `200 OK`.
  - Backend Lint & Tests: `docker compose exec -T backend ruff check app tests alembic` (`All checks passed!`) y suite completa `docker compose exec -T backend python -m pytest -v` (`157 passed in 35.37s`, incluyendo `tests/test_settlement_pdf.py` y `test_seed.py`).

### Iteración #35 · Inspección y Reprocesamiento de Cola DLQ (`dlq:vlm_failed`) desde FinOps (2026-12-14)

- **Contexto / Sub-tarea:** Sub-tarea `6.8` (`PLAN_FASE_2.md`).
- **Cambios implementados:**
  1. **Backend (`GET /v1/analytics/dlq` + `POST /v1/analytics/dlq/{claim_id}/retry`):** Se definieron `DlqIncidentItemResponse`, `DlqListResponse` y `DlqRetryResponse` en `backend/app/schemas/analytics.py` (`schemas/__init__.py`, sin punto flotante y `extra="forbid"`); se implementaron los endpoints en `backend/app/api/v1/analytics.py` (RBAC `PERITO_AUDITOR` y `GERENTE_ANTIFRAUDE`, filtro estricto por `tenant_id` tanto en Redis `dlq:vlm_failed` como en fallback `in_memory_dlq`, lectura unificada de `request.app.state.settings`, recuperación automática del Circuit Breaker al reprocesar, eliminación selectiva de `(tenant_id, claim_id)` al completar análisis no degradado, restauración de `set_tenant_context` post-commit del orquestador y registro en `AuditLog(accion="DLQ_VLM_RETRY")`).
  2. **Frontend (`FinOpsDashboardPage.tsx`):** Tipos espejo y etiqueta `DLQ_VLM_RETRY` en `frontend/src/types/domain.ts`, helpers `fetchDlqIncidents` y `retryDlqClaim` en `frontend/src/api/client.ts`, y nueva pestaña `Cola DLQ` en `FinOpsDashboardPage.tsx` con contador en vivo, estado del Circuit Breaker, tabla responsiva de incidentes, botón `Reintentar` por fila y acceso directo `Auditar`.
- **Incidencias resueltas:**
  - Durante las pruebas de integración se detectó que `Depends(get_settings)` en los nuevos endpoints ignoraba `request.app.state.settings` (`llm_backend="mock"` en `create_app`), causando discrepancia al consultar el Circuit Breaker respecto a `get_finops_analytics`. Se unificó la resolución con `getattr(request.app.state, "settings", None) or get_settings()`.
- **Verificación integral:**
  - Frontend: `cd frontend; npm run typecheck; npm run build` (`tsc --noEmit` + `vite build`, código `0`).
  - Docker & Healthcheck: `docker compose up -d --build backend frontend` y `GET http://localhost:8000/v1/health` → `200 OK` (`postgres: true`, `postgres_pgvector: true`, `redis: true`).
  - Backend Lint & Tests: `docker compose exec -T backend ruff check app tests alembic` (`All checks passed!`) y suite completa `docker compose exec -T backend python -m pytest -v` (`158 passed in 42.73s`, incluyendo `tests/test_dlq_analytics.py` y `test_seed.py`).

### Iteración #36 · Revisión de Propósito Operativo, Rediseño de Matriz RBAC y Decisión Antifraude Binaria (2026-12-15)

- **Fecha / etapa:** 2026-12-15 · Post-Sub-tarea 6.9 / Planificación de Sub-tarea `6.10` (`PLAN_FASE_2.md`)
- **Herramienta y modelo utilizados:** Antigravity (asistente IA en modo planificación de solo lectura sobre el repositorio)
- **Objetivo y contexto:** Clarificar el propósito operativo de VisioPeritaje IA y alinear la matriz de permisos RBAC entre `TALLER`, `PERITO_AUDITOR` y `GERENTE_ANTIFRAUDE` con el flujo real de negocio de una aseguradora y su red de talleres homologados, contrastando el diseño esperado contra las rutas y vistas actualmente implementadas.
- **Prompt o intercambio:** El usuario consultó el propósito general y propuso una distribución concreta de responsabilidades: `TALLER` carga siniestros y solo ve seguimiento de sus propios expedientes sin poder ejecutar análisis IA; `PERITO_AUDITOR` carga siniestros, ejecuta auditoría IA, calcula baremo y mantiene el catálogo en solo lectura; `GERENTE_ANTIFRAUDE` puede ejecutar todo el flujo operativo (carga, auditoría IA, baremo) y además decidir si continuar o rechazar ante un posible fraude. Tras el análisis comparativo contra el código actual, el usuario confirmó la matriz propuesta y el Detalle 1 (ocultar alertas internas de fraude y baremo preliminar al taller hasta liquidación oficial), descartó el Detalle 2 (renombrar la etiqueta visual del rol gerente) y solicitó incorporarlo al plan de trabajo y a la bitácora.
- **Propuesta de IA:** A partir de la inspección directa del backend (`claims.py`, `settlement.py`, `vehicles.py`, `admin.py`, `analytics.py`, `models/claim.py`, `models/enums.py`) y frontend (`App.tsx`, `AdjusterConsolePage.tsx`), la IA validó el planteo por control de conflicto de interés y FinOps, e identificó brechas concretas del estado actual: (1) `TALLER` aún podía disparar `POST /v1/claims/{claim_id}/analyze-damage` y veía el botón *"Analizar IA"*; (2) `GERENTE_ANTIFRAUDE` estaba bloqueado para crear siniestros, subir evidencia/presupuestos y dar de alta vehículos/fotos previas; (3) ante fraude solo existía `POST /fraud/clear` (continuar), faltando el rechazo formal pese a existir `SiniestroEstado.RECHAZADO` y `LiquidacionEstado.RECHAZADA` en `enums.py`; y (4) propuso dos definiciones complementarias: estado neutro *"En revisión técnica"* para talleres sin filtrar señales antifraude (Detalle 1) y renombrado opcional de etiqueta del rol gerente en UI (Detalle 2).
- **Decisión humana:** `Modifiqué` — Se aprobó la matriz RBAC completa y el Detalle 1 (seguimiento neutro y confidencialidad antifraude para `TALLER` hasta `LIQUIDADO_OFICIAL`), y se rechazó el Detalle 2 (mantener intacta la denominación actual de `GERENTE_ANTIFRAUDE` para evitar cambios cosméticos innecesarios).
- **Verificación:** Inspección estática de solo lectura sobre `backend/app/api/v1/{claims,settlement,vehicles,admin,analytics}.py`, `backend/app/models/{claim,enums}.py`, `frontend/src/App.tsx`, `frontend/src/pages/AdjusterConsolePage.tsx` y `docs/Expediente_Completo_VisioPeritaje_IA.md` (iteración puramente de análisis y documentación; sin cambios de código ejecutables aún).
- **Cambio en el proyecto (antes / después y versión):** Sin commit aún (edición documental en working tree). *Antes:* `docs/PLAN_FASE_2.md` cerraba la Fase 6 en `6.9` con `TALLER` habilitado para invocar análisis IA, `GERENTE_ANTIFRAUDE` bloqueado en captura de siniestros/vehículos y flujo antifraude solo de absolución (`fraud/clear`). *Después:* se añade la sub-tarea pendiente `6.10` en `docs/PLAN_FASE_2.md` con la nueva matriz RBAC, la vista neutra de taller y el endpoint `POST /v1/claims/{claim_id}/fraud/reject`, registrando toda la decisión en `docs/bitacora_cowork_fase2.md`.
- **Pendiente:** Implementar la sub-tarea `6.10` en backend y frontend, actualizar los tests existentes afectados por los nuevos permisos RBAC (bloqueo `403` de `TALLER` en `analyze-damage`, permisos ampliados de `GERENTE_ANTIFRAUDE` en siniestros/vehículos y flujo `fraud/reject`), validar con `pytest`, `ruff`, `npm run typecheck` y `npm run build`, y crear los commits atómicos correspondientes.

### Iteración #37 · Implementación de Matriz RBAC Operativa, Decisión Antifraude Binaria y Vista Neutra de Taller (2026-12-15)

- **Fecha / etapa:** 2026-12-15 · Sub-tarea `6.10` (`PLAN_FASE_2.md`)
- **Herramienta y modelo utilizados:** Antigravity (flujo plan-execute sobre backend FastAPI, frontend React/TypeScript, Docker Compose y `pytest`)
- **Objetivo y contexto:** Materializar de punta a punta la nueva matriz RBAC operativa definida en la Iteración #36: restringir el análisis VLM al cuerpo técnico de la aseguradora (`PERITO_AUDITOR` y `GERENTE_ANTIFRAUDE`), mantener al `TALLER` con seguimiento neutro y confidencialidad antifraude/baremo hasta `LIQUIDADO_OFICIAL`, habilitar a `GERENTE_ANTIFRAUDE` para operar el flujo completo de siniestros y vehículos sin renombrar el rol, y completar la decisión antifraude binaria (`fraud/clear` vs. `fraud/reject`).
- **Prompt o intercambio:** Tras aprobar la incorporación al plan y a la bitácora, el usuario solicitó ejecutar primero el commit documental pendiente (`9c92b2e`) y luego implementar íntegramente la sub-tarea `6.10`.
- **Propuesta de IA:** Se diseñó e implementó la solución coordinada en 4 capas:
  1. **Rechazo antifraude en backend:** `FraudRejectRequest` (`extra="forbid"`, motivo mínimo de 20 caracteres) en `backend/app/schemas/settlement.py` y `schemas/__init__.py`; función `reject_fraud_claim_with_audit` en `backend/app/services/settlement_engine.py` (cero punto flotante, cierre en `RECHAZADO`/`RECHAZADA`, reserva e indemnización en `Decimal("0.00")`, payload ERP `CIERRE_RECHAZO` con `sha256_integrity` y registro `AuditLog(accion="FRAUD_CONFIRMED_REJECTED")`); y endpoint `POST /v1/claims/{claim_id}/fraud/reject` en `backend/app/api/v1/settlement.py` exclusivo de `GERENTE_ANTIFRAUDE`.
  2. **RBAC y vista neutra `TALLER` en backend:** en `backend/app/api/v1/claims.py` se retiró `UserRole.TALLER` de `POST /{claim_id}/analyze-damage`, se sumó `UserRole.GERENTE_ANTIFRAUDE` a alta de siniestros, carga de evidencia, OCR y ampliaciones, y se enmascararon para `TALLER` tanto `list_claims` como `get_claim_detail` (`BLOQUEADO_ANTIFRAUDE` → `PENDIENTE_AUDITORIA_HUMANA`, ocultamiento de `flag_sospecha_fraude`, `flag_alerta_exif`, `alerta_ela`, `twin_claim_id`, `dictamenes_ia` y `liquidacion_oficial`/montos CESVI previos a `LIQUIDADO_OFICIAL` + `APROBADA_OFICIAL`). En `backend/app/api/v1/vehicles.py` se habilitó a `GERENTE_ANTIFRAUDE` para alta de vehículos y fotos de inspección previa.
  3. **Frontend (`App.tsx`, `AppShell.tsx`, páginas y paneles):** se habilitó la ruta de captura y alta de vehículos/fotos previas para `GERENTE_ANTIFRAUDE`, se ocultó *"Analizar IA"* en `MobileCapturePage.tsx` y `AdjusterConsolePage.tsx` para `TALLER`, se adaptó `ClaimsListPage.tsx`, `OnboardingCompare.tsx` y `CesviAuditPanel.tsx` con vista neutra (*"En revisión técnica"*, sin señales antifraude ni KPIs/baremo preliminar antes del cierre oficial), y se incorporó el botón y modal `<dialog>` nativo *"Confirmar fraude y rechazar"* junto a `"Desestimar falso positivo"` y la etiqueta `FRAUD_CONFIRMED_REJECTED` en `AuditTimelinePanel.tsx`.
  4. **Suite de tests backend:** se actualizaron las expectativas RBAC en `test_claims.py`, `test_vehicles.py`, `test_budget_ocr.py`, `test_budget_supplements.py` y `test_vlm_resilience.py`, y se añadieron `test_taller_rbac_analyze_forbidden_and_neutral_antifraud_masking` y `test_antifraud_exc03_confirm_fraud_reject_rbac_zero_reserve_and_audit_log`.
- **Decisión humana:** `Acepté` — El usuario delegó la ejecución integral de la sub-tarea `6.10` manteniendo la especificación aprobada en la Iteración #36.
- **Verificación:**
  - Frontend: `cd frontend; npm run typecheck; npm run build` (`tsc --noEmit` + `tsc -b && vite build`, código `0`).
  - Docker & Healthcheck: `docker compose up -d --build backend frontend` y `GET http://localhost:8000/v1/health` → `200 OK` (`postgres: true`, `postgres_pgvector: true`, `redis: true`).
  - Backend Lint & Tests: `docker compose exec -T backend ruff check app tests alembic` (`All checks passed!`) y `docker compose exec -T backend python -m pytest -v` (`160 passed, 9 warnings in 34.36s`), tras limpiar el expediente manual residual `#2026-179114` en Postgres para restaurar el seed limpio de `test_seed.py`.
- **Cambio en el proyecto (antes / después y versión):** Commits `9c92b2e` (cierre documental de Iteración #36) y `b7244d8` (`feat(rbac): matriz operativa por rol, decision antifraude binaria y vista neutra de taller`, `24` archivos modificados entre `backend/` y `frontend/`). *Antes:* `TALLER` podía invocar el análisis VLM y veía alertas de fraude/baremo preliminar; `GERENTE_ANTIFRAUDE` no podía cargar siniestros/vehículos ni rechazar formalmente fraude mediante endpoint dedicado. *Después:* matriz RBAC 1:1 en backend y frontend, confidencialidad antifraude para talleres y decisión antifraude binaria auditada en `AuditLog` (`FRAUD_CONFIRMED_REJECTED` / `ANTIFRAUD_FALSE_POSITIVE_CLEARED`).
- **Pendiente:** Continuar con la **Fase 7 · Blindaje OWASP y Prueba de IA Local (`SLMs`)** (`7.1`, `7.2` y `7.3` en `PLAN_FASE_2.md`).

### Iteración #38 · Atribución Visible de Taller en Auditorías y Combobox de Talleres Disponibles (2026-12-15)

- **Fecha / etapa:** 2026-12-15 · Sub-tarea `6.11` (`PLAN_FASE_2.md`)
- **Herramienta y modelo utilizados:** Antigravity (modelo Gemini 4 Hydrogen, modo planificación + ejecución directa sobre FastAPI, React/TypeScript, Docker Compose y `pytest`)
- **Objetivo y contexto:** Resolver la falta de visibilidad sobre qué taller cargó cada siniestro en la bandeja y consola de auditoría, y eliminar errores de tipeo al asignar o presupuestar talleres reemplazando inputs de texto libre por selectores alimentados desde los talleres activos del tenant.
- **Prompt o intercambio:** El usuario consultó cómo crear usuarios y cómo identificar a qué taller pertenece cada auditoría; tras confirmar que el alta de usuarios ya existía en `AdminCatalogPage` (`GERENTE_ANTIFRAUDE`), solicitó añadir al plan y luego implementar la atribución visible de taller junto con un combobox de talleres disponibles para evitar errores de tipeo.
- **Propuesta de IA:**
  1. **Backend (`schemas/claim.py`, `schemas/__init__.py`, `api/v1/claims.py`):** se expusieron `creado_por_nombre`, `creado_por_rol`, `taller_codigo` y `taller_origen_nombre` en `ClaimSummaryResponse` y `ClaimDetailResponse` con `selectinload(Siniestro.creado_por_user)`; se agregó el endpoint `GET /v1/claims/workshops` (`WorkshopListResponse`) devolviendo solo usuarios `TALLER` activos del tenant sin credenciales ni emails; y se reforzó `list_claims` con `.where(Siniestro.tenant_id == current_user.tenant_id)` explícito.
  2. **Frontend (`types/domain.ts`, `api/client.ts`, `ClaimsListPage.tsx`, `AdjusterConsolePage.tsx`, `MobileCapturePage.tsx`, `CesviAuditPanel.tsx`):** se añadieron badges de taller y búsqueda por nombre/código en bandeja y consola para roles internos, y se reemplazaron los campos de texto libre en presupuesto inicial, ampliación de presupuesto y sign-off ERP por selectores `<select>` conectados a `listWorkshops()`.
  3. **Tests (`backend/tests/test_claims.py`):** se agregó `test_workshops_endpoint_and_claim_workshop_attribution` validando `401`, aislamiento multi-tenant, filtrado de talleres inactivos, ausencia de `email` y atribución completa en `POST /v1/claims` y `GET /v1/claims`.
- **Decisión humana:** `Acepté` — El usuario aprobó agregar la sub-tarea al plan e implementarla junto con el combobox de talleres disponibles.
- **Verificación:**
  - Frontend: `cd frontend; npm run typecheck; npm run build` (`tsc --noEmit` + `tsc -b && vite build`, código `0`).
  - Docker & Healthcheck: `docker compose up -d --build backend frontend` y `GET http://localhost:8000/v1/health` → `200 OK` (`postgres: true`, `postgres_pgvector: true`, `redis: true`).
  - Backend Lint & Tests: `docker compose exec -T backend ruff check app tests alembic` (`All checks passed!`) y `docker compose exec -T backend python -m pytest -v` (`160 passed`, incluyendo `test_workshops_endpoint_and_claim_workshop_attribution`, y `1` fallo en `test_seed_is_idempotent_and_populates_expected_counts` por el usuario `taller@taller.com` creado manualmente por el usuario en la BD local).
- **Cambio en el proyecto (antes / después y versión):** Commit funcional `8e6fc3c` (`feat(claims): atribucion visible de taller en auditorias y selector combobox de talleres`, `10` archivos modificados). *Antes:* la bandeja y consola no mostraban qué taller había cargado cada siniestro y los nombres/códigos de taller se tipeaban manualmente. *Después:* la atribución de taller es visible y buscable en bandeja/consola y los tres flujos de selección de taller usan comboboxes sincronizados con los talleres activos del tenant.
- **Pendiente:** Continuar con la **Fase 7 · Blindaje OWASP y Prueba de IA Local (`SLMs`)** (`7.1`, `7.2` y `7.3` en `PLAN_FASE_2.md`).


### Iteración #39 · Rate Limiting Redis (OWASP API4), Headers HTTP y Privacidad PII (2026-12-15)

- **Fecha / etapa:** 2026-12-15 · Sub-tarea `7.1` (`PLAN_FASE_2.md`)
- **Herramienta y modelo utilizados:** Antigravity (planificación y ejecución con skills `visio-owasp-security` y `visio-bitacora-commit` sobre FastAPI, Redis 7, Docker Compose y `pytest`)
- **Objetivo y contexto:** Implementar el blindaje OWASP API4 (rate limiting en Redis por IP y usuario), completar las cabeceras HTTP de seguridad (OWASP API3) y endurecer la máscara PII (Ley 25.326) en logs, campos estructurados y errores `422`, asegurando cero regresiones en la suite existente.
- **Prompt o intercambio:** El usuario solicitó continuar con la iteración siguiente (`"Continuemos con la itreacion que sigue"`) para ejecutar la sub-tarea `7.1` de la Fase 7 y, tras validar la implementación y las pruebas, confirmó (`"si"`) el registro en bitácora y el commit atómico.
- **Propuesta de IA:**
  1. **Configuración 12-Factor (`backend/app/core/config.py`, `.env.example`):** se agregaron `rate_limit_enabled`, `rate_limit_key_prefix`, `rate_limit_trust_proxy_headers`, `rate_limit_ip_per_minute` (`300`), `rate_limit_login_per_minute` (`120`), `rate_limit_login_failures_per_minute` (`10`) y `rate_limit_upload_per_minute` (`30`), preservando `rate_limit_claims_per_hour` (`20`) y `rate_limit_analyze_per_minute` (`10`).
  2. **Rate Limiter Redis + fallback en memoria (`backend/app/core/rate_limit.py`):** se implementó `RedisRateLimiter` con script Lua atómico de ventana fija en Redis, fallback acotado en memoria (`_InMemoryRateLimitStore`, máx. `10.000` claves), `extract_client_ip` (respetando `X-Forwarded-For` solo con `rate_limit_trust_proxy_headers=True`), `hash_identifier` SHA-256 sin PII en claves Redis, `RateLimitDecision` (`X-RateLimit-*`, `Retry-After`) y `RateLimitExceededError`.
  3. **Headers OWASP, Middleware y Máscara PII (`backend/app/main.py`, `backend/app/core/logging.py`):** se inyectaron `Permissions-Policy`, `Cache-Control: no-store` y `Strict-Transport-Security` (en HTTPS/producción), se amplió `expose_headers` CORS, se aplicó cuota global por IP (`api_ip`) en `/v1/*` excluyendo `/v1/health` y `OPTIONS`, se registró `@application.exception_handler(RateLimitExceededError)` (`HTTP 429` JSON con `request_id`), y se amplió `mask_pii` (Bearer JWT, API keys `AIza...`/`sk-...`, `documento`/`doc.`, patentes de terceros en contexto explícito preservando patente propia/montos/fechas) junto con `mask_pii_value` sobre `_STRUCTURED_FIELDS` de `JsonFormatter` y mensajes de `RequestValidationError`.
  4. **Cuotas por endpoint y aislamiento en pruebas (`auth.py`, `claims.py`, `analytics.py`, `tests/test_rate_limit.py`, `tests/conftest.py`):** se protegieron `POST /v1/auth/login` (IP + fallos anti fuerza bruta), `create_claim`, `upload_evidence_pack`, `analyze_claim_damage`, `parse_budget_document_endpoint` y `retry_dlq_claim`. Al correr la suite completa se detectó contaminación entre pruebas sobre `visio:rl:api_ip:127.0.0.1` (`11` fallos `429` en `test_vlm_resilience.py` al superar 300 requests en <1 min), lo cual se resolvió sin debilitar las cuotas de producción creando `backend/tests/conftest.py` para aislar `RATE_LIMIT_KEY_PREFIX` por test.
- **Decisión humana:** `Acepté` — El usuario validó avanzar con la sub-tarea `7.1` del plan y confirmó el registro en bitácora y commit atómico.
- **Verificación:**
  - Rebuild y lint: `docker compose up -d --build backend` y `docker exec visio-backend sh -c "ruff check app tests alembic"` (`All checks passed!`).
  - Pruebas focalizadas: `pytest tests/test_rate_limit.py tests/test_health.py tests/test_vision_contract.py tests/test_auth.py -v` (`54 passed`).
  - Suite completa: `docker exec visio-backend pytest -q` (`168 passed`, `1` fallo conocido en `test_seed_is_idempotent_and_populates_expected_counts` por datos manuales previos en la BD local: `users: 7`, `siniestros: 8`).
  - Endpoint en vivo: `curl.exe --noproxy '*' -sS -i http://127.0.0.1:8000/v1/health` → `HTTP/1.1 200 OK` con `x-content-type-options: nosniff`, `x-frame-options: DENY`, `referrer-policy: strict-origin-when-cross-origin`, `content-security-policy: default-src 'none'; frame-ancestors 'none'`, `permissions-policy: camera=(), microphone=(), geolocation=()` y `cache-control: no-store`.
- **Cambio en el proyecto (antes / después y versión):** Commit `4f486ce` (`feat(security): rate limiting Redis OWASP API4, headers HTTP y mascara PII`, `10` archivos en `backend/` y `.env.example`). *Antes:* las variables `rate_limit_*` existían en `Settings` sin enforcement en Redis ni cabeceras `Permissions-Policy`/`Cache-Control`/`HSTS`, y `mask_pii` no cubría Bearer JWT, API keys ni patentes de terceros. *Después:* la API aplica rate limiting distribuido en Redis con fallback en memoria y `HTTP 429` tipado por IP, login fallido y usuario, expone headers OWASP completos y redacta credenciales/PII en logs, prompts y errores `422`.
- **Pendiente:** Continuar con las sub-tareas `7.2` (`backend/tests/test_security_owasp.py` y `scripts/security_audit_check.py`) y `7.3` (`scripts/benchmark_local_ollama.py`) de `docs/PLAN_FASE_2.md`.

### Iteración #40 · Suite Automatizada OWASP y Script de Auditoría de Cero Secretos (2026-12-15)

- **Fecha / etapa:** 2026-12-15 · Sub-tarea `7.2` (`PLAN_FASE_2.md`)
- **Herramienta y modelo utilizados:** Antigravity (flujo plan-execute con skills `visio-owasp-security`, `visio-cowork-delivery` y `visio-bitacora-commit` sobre FastAPI, PostgreSQL RLS, Redis 7, Docker Compose y `pytest`)
- **Objetivo y contexto:** Construir la suite automatizada dedicada a los 4 vectores OWASP obligatorios (`LLM01`, `API3`, `Privacidad Ley 25.326` y `API4`) y el script CLI de auditoría de seguridad/cero secretos para cerrar el blindaje previo al benchmark local (`7.3`) y al despliegue (`Fase 8`), generando evidencia verificable en `docs/evidencia_entrega_2/`.
- **Prompt o intercambio:** El usuario solicitó ejecutar la iteración `7.2` (`"Realiza la iteracion 7.2"`).
- **Propuesta de IA:**
  1. **Suite OWASP (`backend/tests/test_security_owasp.py`):** 14 pruebas automatizadas cubriendo:
     - `LLM01`: neutralización de delimitadores, Unicode zero-width/bidi, tokens de rol, directivas de inyección y truncamiento en `sanitize_untrusted_text`, encapsulamiento XML en `build_sanitized_vlm_prompt` y `parse_budget_document` (PDF con inyección), más `extra="forbid"` y rechazo de montos/NaN/bboxes invertidos en esquemas VLM.
     - `API3`: rechazo de `JWT_SECRET_KEY` débil en producción, escaneo de cero secretos en `backend/app/`, manejo `500` sin stack traces con las 6 cabeceras OWASP, rechazo de JWT forjado/expirado/manipulado/`alg=none`, aislamiento RBAC por rol con máscara neutra para `TALLER`, y aislamiento multi-tenant vía API + PostgreSQL RLS real bajo rol `NOSUPERUSER NOBYPASSRLS`.
     - `Privacidad (Ley 25.326)`: máscara de DNI, CUIT, CBU, teléfonos, emails, patentes de terceros y credenciales en logs JSON, prompts y errores `422`; difuminado de rostros y stripping total de EXIF/GPS antes de generar WebP `1024x1024`; y ausencia de emails/credenciales en `GET /v1/claims/workshops`.
     - `API4`: `HTTP 429` + `Retry-After` en Redis, bloqueo de login fuerza bruta sin PII en claves Redis, fallback en memoria, rechazo de payloads excedidos (`413`), MIME falso (`422`) y fotos borrosas/oscuras (`EXC_01_OPTICAL_QUALITY`, `422`) a costo `USD 0`, más límites FinOps `USD 0.025`/siniestro y presupuesto diario.
  2. **Script CLI de auditoría (`scripts/security_audit_check.py`):** implementado únicamente con biblioteca estándar Python 3.12+ (UTF-8 seguro en Windows/Linux, `--base-url`, `--skip-live`, `--timeout`, `--json-out`), ejecutando 5 checks de higiene Git/cero secretos, 8 checks estáticos/AST OWASP (incluyendo 0 `float` en `settlement_engine.py`) y 4 checks HTTP en vivo ignorando proxies locales (`ProxyHandler({})`).
  3. **Evidencia de Silicio (`docs/evidencia_entrega_2/phase7_owasp_audit.{json,md}`):** reporte JSON y resumen Markdown con salidas reales verbatim de `pytest` y `security_audit_check.py`.
- **Decisión humana:** `Acepté` — El usuario aprobó el plan de ejecución de la sub-tarea `7.2`. Durante la primera ejecución de pruebas se detectó y corrigió en el test RBAC que `siniestros.twin_claim_id` posee restricción FK real hacia `siniestros.id` (creando el expediente gemelo previo y limpiando `twin_claim_id = NULL` en el teardown), además de ajustar dos líneas >100 caracteres para Ruff.
- **Verificación:**
  - Rebuild y lint: `docker compose up -d --build backend`, `docker exec visio-backend ruff check app tests alembic` (`All checks passed!`), `python -m py_compile scripts/security_audit_check.py` y Ruff por stdin sobre `scripts/security_audit_check.py` (`All checks passed!`).
  - Suite OWASP: `docker exec visio-backend pytest tests/test_security_owasp.py -v` (`14 passed in 4.10s`).
  - Auditoría CLI: `python scripts/security_audit_check.py --base-url http://127.0.0.1:8000 --json-out docs/evidencia_entrega_2/phase7_owasp_audit.json` (`17/17 checks OK, 0 fallos`) y `python scripts/security_audit_check.py --skip-live` (`13/13 checks OK, 0 fallos`).
  - Regresión backend: `docker exec visio-backend pytest -q` (`182 passed`, 1 fallo conocido en `test_seed_is_idempotent_and_populates_expected_counts` por `users: 7`, `siniestros: 8` de pruebas manuales previas en la BD local).
- **Cambio en el proyecto (antes / después y versión):** Commit funcional `test(security): suite OWASP LLM01/API3/API4 y auditoria de privacidad` + commit documental de cierre. *Antes:* los controles OWASP implementados en `7.1` y fases previas carecían de una suite unificada de los 4 vectores y de un script CLI automatizado de auditoría pre-deploy y detección de secretos. *Después:* el repositorio cuenta con `backend/tests/test_security_owasp.py`, `scripts/security_audit_check.py` y evidencia trazable en `docs/evidencia_entrega_2/phase7_owasp_audit.{json,md}`.
- **Pendiente:** Continuar con la sub-tarea `7.3` (`scripts/benchmark_local_ollama.py` — Benchmark Empírico con Ollama Local vs. Gemini Cloud) y luego `Fase 8` de despliegue en producción.
