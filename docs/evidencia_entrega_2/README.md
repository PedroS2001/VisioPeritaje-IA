# Paquete de Evidencias de Silicio — Entrega 2 (`VisioPeritaje IA`)

Índice consolidado de artefactos verificables en disco para la auditoría docente y la elaboración del informe técnico de **Entrega 2 (`docs/Entrega_2_N2.docx`, Secciones 1 a 8)**. Todos los enlaces, capturas, payloads JSON, métricas en milisegundos, tokens, costos en USD y salidas de consola citados a continuación corresponden a ejecuciones reales registradas en este directorio.

---

## Portada · Tabla Obligatoria de Acceso Directo

| Recurso Obligatorio | URL / Enlace Directo | Verificación |
| :--- | :--- | :--- |
| **Repositorio de Código (GitHub)** | https://github.com/PedroS2001/VisioPeritaje-IA | Historial progresivo atómico (Fases `0` → `8`, `0` secretos en árbol rastreado) |
| **Aplicación en Vivo (Vercel)** | https://visio-peritaje-ia.vercel.app | Validación E2E en navegador desktop (`1440×900`) y móvil (`390×844`) |
| **Backend API en Vivo (Render)** | https://visioperitaje-api.onrender.com | FastAPI + Supabase PostgreSQL/`pgvector` + Storage S3 + Upstash Redis + Gemini |
| **Documentación OpenAPI / Swagger** | https://visioperitaje-api.onrender.com/docs | `HTTP 200` (`231.24 ms`) con cabeceras OWASP completas |
| **Healthcheck de Producción** | https://visioperitaje-api.onrender.com/v1/health | `HTTP 200` (`postgres_pgvector: true`, `redis: true`, `llm_backend: "gemini"`) |

---

## Secciones 1 y 2 · Arquitectura Técnica Definitiva y Stack Justificado

- **Visión general y diagrama Mermaid actualizado (Cloud + Local-Ready):** [`README.md`](../../README.md)
- **Especificación técnica completa (Entrega 1):** [`docs/Expediente_Completo_VisioPeritaje_IA.md`](../Expediente_Completo_VisioPeritaje_IA.md)
- **Plan maestro y trazabilidad por sub-tarea (`0.1` → `8.3`):** [`docs/PLAN_FASE_2.md`](../PLAN_FASE_2.md)
- **Esquema ACID, `pgvector` HNSW y políticas RLS forzadas:** [`backend/alembic/versions/0001_initial_schema.py`](../../backend/alembic/versions/0001_initial_schema.py)
- **Infraestructura reproducible y deploy cloud:** [`docker-compose.yml`](../../docker-compose.yml), [`render.yaml`](../../render.yaml), [`frontend/vercel.json`](../../frontend/vercel.json), [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml)

---

## Sección 3 · Evidencia Empírica de Silicio

### 3.1 Capturas de Pantalla del Frontend (`11` capturas verificadas)

#### Producción en Vivo (`https://visio-peritaje-ia.vercel.app` · Fase 8 + Imágenes Reales)

| Captura | Viewport | Escenario Documentado |
| :--- | :---: | :--- |
| [`phase8_prod_login_desktop.png`](phase8_prod_login_desktop.png) | `1440×900` | Pantalla principal de Login JWT en producción con indicador `Sistema operativo` y selector rápido RBAC |
| [`phase8_prod_bandeja_sla_desktop.png`](phase8_prod_bandeja_sla_desktop.png) | `1440×900` | Bandeja de Siniestros y semáforo SLA Art. 56 con los 4 expedientes de flota real (`Peugeot 208`, `Fiat Cronos`, `Renault Kangoo`, `Volkswagen Gol Trend`) y `#2026-E2E-PROD-82` |
| [`phase8_prod_consola_perito_wf2.png`](phase8_prod_consola_perito_wf2.png) | `1440×900` | Consola del Perito (Wireframe 2) sobre `#2026-088412`: foto WebP real del `Peugeot 208` desde Supabase S3 (`82.902 B`), Bounding Boxes SVG (`94%`, `96%`) y auditoría CESVI (`$ 1.420.000 → $ 340.000`, neto `$ 220.000`) |
| [`phase8_prod_finops_dashboard.png`](phase8_prod_finops_dashboard.png) | `1440×900` | Dashboard FinOps en vivo: ahorro CESVI `$ 3.845.000` (`28.17%`), `14.513` tokens (`6` análisis, `USD 0.0203`), latencia media `2393.17 ms`, `pgvector 0.9600` y Circuit Breaker `CLOSED` |
| [`phase8_prod_captura_movil_422_blur.png`](phase8_prod_captura_movil_422_blur.png) | `390×844` | Asistente móvil (Wireframe 1): rechazo local inmediato en borde ante foto borrosa (Nielsen #5) |
| [`phase8_prod_captura_movil_webp.png`](phase8_prod_captura_movil_webp.png) | `390×844` | Asistente móvil (Wireframe 1): compresión WebP `1024×1024` en cliente sobre foto JPEG real (`cronos_1/frente.jpg`: `474.8 KB → 55.8 KB`, `-88%`) sin desborde horizontal (`scrollWidth = 390 px`) |

#### Entorno Local Reproducible (`Docker Compose` · Fase 5)

| Captura | Viewport | Escenario Documentado |
| :--- | :---: | :--- |
| [`phase5_login_desktop.png`](phase5_login_desktop.png) | `1440×900` | Pantalla de Login JWT con accesos demo RBAC |
| [`phase5_bandeja_sla_desktop.png`](phase5_bandeja_sla_desktop.png) | `1440×900` | Bandeja de Siniestros y filtros SLA Art. 56 |
| [`phase5_consola_perito_wf2.png`](phase5_consola_perito_wf2.png) | `1440×900` | Consola del Perito Wireframe 2 (`#2026-088412`: `$ 1.420.000` vs. `$ 340.000`, neto `$ 220.000`) |
| [`phase5_finops_dashboard.png`](phase5_finops_dashboard.png) | `1440×900` | Dashboard FinOps (`$ 3.385.000` ahorro CESVI · `26.04%`) |
| [`phase5_captura_movil_wf1.png`](phase5_captura_movil_wf1.png) | `390×844` | Captura guiada móvil con silueta SVG en 5 pasos |

### 3.2 Trazas Reales de Terminal, HTTP `200`, Latencias (`ms`) y Tokens

#### Capturas Reales de Consola Windows Terminal (`21/12/2026` · `scripts/capture_traces.py`)

| Captura PNG | Comando Reproducible | Alcance (Producción · Solo Lectura) |
| :--- | :--- | :--- |
| [`traza_3_1_smoke_prod_consola.png`](traza_3_1_smoke_prod_consola.png) | `python scripts/capture_traces.py --traza 3.1 --warmup` | Smoke completo contra Render: `health`, `docs` (OWASP), `login`, `claims` (`6` casos), WebP real S3 (`82.902 B` `RIFF...WEBP`) y FinOps (`14.513` tok, `USD 0.020255`, ahorro `29.46%`, `cb=CLOSED`, `dlq=3`) |
| [`traza_3_2_vlm_analyze_consola.png`](traza_3_2_vlm_analyze_consola.png) | `python scripts/capture_traces.py --traza 3.2` | Dictamen VLM persistido de `#2026-E2E-PROD-82` (`gemini-3-flash-preview`, `2.518` tok, `USD 0.001316`, `PIEZA_GUARDABARROS_DEL_DER`, `0` campos monetarios) |
| [`traza_3_3_settlement_erp_consola.png`](traza_3_3_settlement_erp_consola.png) | `python scripts/capture_traces.py --traza 3.3` | Liquidación determinística CESVI (`ARS 650.000,00 → 190.000,00`, neto `70.000,00`) y registro `AuditLog SETTLEMENT_SIGN_OFF` (`301f04da-...`) |

#### Payloads JSON Crudos

| Archivo JSON | Entorno | Endpoints / Flujo Verificado | Métricas Clave Observadas |
| :--- | :--- | :--- | :--- |
| [`phase8_prod_api_smoke_http200.json`](phase8_prod_api_smoke_http200.json) | Producción (Render + Supabase + Upstash) | `GET /v1/health`, `GET /docs`, `POST /v1/auth/login`, `GET /v1/claims`, `GET /v1/claims/{id}`, `GET .../image` (WebP S3), `GET /v1/analytics/finops` | Todos `HTTP 200` (`790.60 ms` health, `217.92 ms` docs, `2521.63 ms` login, `1202.63 ms` claims, `1446.39 ms` detalle `#2026-088412`, `1441.94 ms` WebP real S3 `82.902 B` `RIFF...WEBP`, `1351.64 ms` finops), `llm_backend: "gemini"`, `5` casos |
| [`phase8_prod_e2e_vlm_settlement_http200.json`](phase8_prod_e2e_vlm_settlement_http200.json) | Producción (Flujo E2E completo `#2026-E2E-PROD-82`) | Barrera `422` → Upload S3 WebP → `gemini-3-flash-preview` → `settlement/calculate` → `sign-off` ERP | `422 EXC_01_OPTICAL_QUALITY` (`1008.26 ms`, USD 0); S3 WebP `102146` bytes (`Lapl. 745.6420`, `pii_rostros_difuminados=1`); Gemini `200` (`2726 ms`, `2263+255=2518` tokens, `USD 0.001316`, `PIEZA_GUARDABARROS_DEL_DER` conf. `0.9400`); CESVI `200` (`2006.07 ms`, `ARS 650.000,00` vs. `190.000,00`, neto `70.000,00`); Sign-off `200` (`1618.32 ms`, `LIQUIDADO_OFICIAL`, `sha256_integrity`) |
| [`phase3_analyze_damage_http200.json`](phase3_analyze_damage_http200.json) | Local (Mock VLM) | `POST /v1/claims/{id}/analyze-damage` | `HTTP 200`, `12 ms`, `735` tokens, `0` campos monetarios, `2` detecciones físicas con bbox normalizado |
| [`phase4_settlement_calculate_http200.json`](phase4_settlement_calculate_http200.json) | Local (Caso `#2026-088412`) | `POST /v1/claims/{id}/settlement/calculate` | `HTTP 200`, `74.45 ms`, taller `ARS 1.420.000,00` vs. CESVI `ARS 340.000,00`, ahorro `ARS 1.080.000,00`, neto `ARS 220.000,00` |
| [`phase4_signoff_erp_http200.json`](phase4_signoff_erp_http200.json) | Local (Ciclo completo) | `calculate` → `adjust` → `sign-off` ERP | `HTTP 200`, `24.67 ms`, `LIQUIDADO_OFICIAL`, `sha256_integrity` y 3 acciones en `AuditLog` |
| [`phase4_analytics_finops_http200.json`](phase4_analytics_finops_http200.json) | Local (RBAC + FinOps) | `GET /v1/analytics/finops` | `HTTP 200` (`10.75 ms`), RBAC `401/403/200`, ahorro promedio `26.04%` (`ARS 3.385.000,00`) |

---

## Sección 4 · Evaluación UX/UI y 5 Heurísticas de Nielsen

Documento detallado: [`phase5_nielsen_audit.md`](phase5_nielsen_audit.md) (complementado con la validación en producción de Fase 8 sobre `https://visio-peritaje-ia.vercel.app`, con `0` errores de consola, `0` errores CORS, `0` HTTP `>= 400` y `0` desborde horizontal en `390×844`).

| Heurística de Nielsen | Estado | Evidencia Verificada en Código y UI |
| :--- | :---: | :--- |
| **#1 · Visibilidad del estado del sistema** | Cumple | Badge en vivo `API Conectada · HTTP 200` + proveedor VLM activo (`AppShell`), stepper de 4 etapas en `MobileCapturePage`, progreso `PASO 1 DE 5` en `GuidedCamera` y estado `Circuit Breaker: CLOSED` en `FinOpsDashboardPage`. |
| **#2 · Coincidencia con el mundo real** | Cumple | Vocabulario asegurador argentino en `domain.ts` (*franquicia*, *baremo CESVI*, *paños de pintura*, *destrucción total ≥ 80%*, *Art. 56 Ley 17.418*), montos ARS formateados y ausencia de errores técnicos crudos. |
| **#3 · Control y libertad del usuario** | Cumple | Cancelación de peticiones HTTP en curso con `AbortController` (`client.ts`), reemplazo/reinicio de capturas en `GuidedCamera` y cierre seguro mediante `<dialog>` nativos en modales de ajuste, absolución y sign-off. |
| **#5 · Prevención de errores** | Cumple | Compresión WebP `1024×1024` + chequeo óptico en cliente (`imageCompressor.ts`: bloqueo de imagen borrosa `Lapl. 0.4` y reducción `2.09 MB → 30.9 KB`), más bloqueo UI de piezas intactas/preexistentes y de `EXC-03`. |
| **#9 · Ayuda para reconocer errores** | Cumple | Componente `ErrorAlert.tsx` (`translateApiError`) traduciendo códigos HTTP/forenses (`422`, `429`, `503`, `409`, `401/403`) en acciones correctivas con botón `Reintentar` y `X-Request-ID` discreto sin stack traces. |

---

## Sección 5 · Log de Ciberseguridad OWASP (4 Vectores Verificados)

Evidencias: [`phase7_owasp_audit.md`](phase7_owasp_audit.md), [`phase7_owasp_audit.json`](phase7_owasp_audit.json), [`phase8_prod_owasp_audit.json`](phase8_prod_owasp_audit.json) y capturas reales de consola Windows Terminal [`traza_5_1_owasp_prod_consola.png`](traza_5_1_owasp_prod_consola.png) (`17/17 checks OK` en vivo contra Render, `21/12/2026`) y [`traza_5_2_pytest_owasp_consola.png`](traza_5_2_pytest_owasp_consola.png) (`14 passed in 5.58s` en Docker `visio-backend`). Suite dedicada: `backend/tests/test_security_owasp.py` (`14 passed`) + CLI `scripts/security_audit_check.py` (`17/17 checks OK` tanto en local como contra `https://visioperitaje-api.onrender.com`).

| Vector / Estándar | Riesgo Mitigado | Implementación en Código y Verificación Real |
| :--- | :--- | :--- |
| **OWASP LLM01** | Inyección de prompt en denuncias, descripciones y OCR de presupuestos | `backend/app/services/vlm/sanitizer.py` (stripping Unicode invisible/bidi, neutralización de delimitadores y encapsulado `<untrusted_document_text>`), `budget_ocr.py` y esquemas `extra="forbid"` sin montos (`vision.py`). |
| **OWASP API3** | Exposición de secretos, fuga de stack traces, fallos de autorización y aislamiento tenant | Cero secretos en Git (`0/166+` archivos), `JWT_SECRET_KEY` robusto exigido en producción, handler global `500` sin trazas con 7 cabeceras HTTP OWASP (incluyendo `HSTS`, `CSP`, `X-Frame-Options: DENY`, `nosniff`, `no-store`), RBAC por rol y RLS forzada en PostgreSQL (`NOSUPERUSER NOBYPASSRLS`). |
| **Privacidad (Ley 25.326)** | Filtración de datos personales y metadatos sensibles en logs, prompts e imágenes | `core/logging.py` (`mask_pii` para DNI/CUIT/CBU/teléfonos/emails/tokens), difuminado facial Haar Cascade y stripping EXIF/GPS antes de generar WebP `1024×1024` (`forensics.py`), más ocultamiento de emails en `GET /v1/claims/workshops`. |
| **OWASP API4** | Abuso de cuota, DoS de billetera VLM y payloads maliciosos | Rate limit atómico Lua en Redis (`HTTP 429` + `Retry-After`) con fallback en memoria (`rate_limit.py`), barrera forense `HTTP 422` (`EXC-01`) a `USD 0`, tope `USD 0.025`/siniestro, techo diario `USD 5.00` y Circuit Breaker → `dlq:vlm_failed`. |

---

## Sección 6 · Registro Crítico de Co-Work (`Punto 7`)

- **Bitácora cronológica completa (`#1` → `#47`):** [`docs/bitacora_cowork_fase2.md`](../bitacora_cowork_fase2.md)
- **Arquitectura de reglas, skills y subagentes:** [`docs/skills/README.md`](../skills/README.md) (`AGENTS.md` + 7 skills `.agents/skills/visio-*` + `red-team-auditor` y `edge-test-engineer`).

### Síntesis de Intervenciones Humanas y Correcciones Críticas Documentadas

| Área / Iteración | Aporte de Co-Work con IA | Corrección / Decisión Crítica del Equipo |
| :--- | :--- | :--- |
| **Motor Determinístico (Fase 4)** | Generación de esquemas Pydantic `Decimal`, cruces CESVI/VIN y suite de integración. | Auditoría `red-team-auditor` y ajuste estricto: `0` referencias `float` (AST), aislamiento DLQ por `tenant_id`, rechazo `Infinity`/`NaN` (`422`) y bloqueo `SELECT ... FOR UPDATE`. |
| **Seguridad OWASP (Fase 7.2)** | Construcción de la suite de 14 pruebas `test_security_owasp.py` y script CLI. | Corrección de integridad referencial en test RBAC (`siniestros.twin_claim_id` FK real) y cobertura real de `NOSUPERUSER NOBYPASSRLS` en Postgres. |
| **IA Local `qwen2.5vl:7b` (Fase 7.3)** | Integración `OllamaLocalVLMProvider` y benchmark comparativo reproducible. | Reemplazo de `qwen2.5vl:3b` (bloqueado por TLS en `pull`) por `qwen2.5vl:7b` cacheado, activación de Structured Outputs JSON Schema para eliminar `VLM_INVALID_RESPONSE` y corrección de atributos OCR en el script. |
| **Despliegue Cloud (Fase 8.1/8.2)** | Blueprint `render.yaml`, `vercel.json` y verificación E2E. | Ajustes reales de producción (`ee6c9df`, `34a94a9`, `6a5f1d8`): SSL/PgBouncer en `asyncpg`, `S3_AUTO_CREATE_BUCKETS=false` en Supabase, tolerancia cold-start en frontend y ajuste de `FORENSICS_TIMEOUT_MS=2500` para CPU cloud. |

---

## Sección 7 · Parte 2: IA Local (`Ollama SLMs`) vs. Gemini Cloud

Evidencias completas: [`phase7_ollama_benchmark.md`](phase7_ollama_benchmark.md), [`phase7_ollama_benchmark.json`](phase7_ollama_benchmark.json) y captura real de consola Windows Terminal [`traza_7_1_ollama_consola.png`](traza_7_1_ollama_consola.png) (`python scripts/capture_traces.py --base-url http://127.0.0.1:8001 --traza 7.1`, flujo E2E real `#2026-OLLAMA-021941`: `HTTP 200`, `226.118 ms`, `qwen2.5vl:7b`, `5.28 GiB RAM / 0.0 GiB VRAM`, `2.827` tokens, `0` campos monetarios, `USD 0.000000`). Ejecutado sobre hardware real `Intel Core i5-1135G7` 4C/8T + `Intel Iris Xe Graphics` sin CUDA + `15.74 GB` RAM, imagen real `docs/images_test/208_1/izquierda.webp`.

| Corrida | Modelo | Estado | Latencia | SLA ≤ 6s | Tokens (In/Out) | Memoria (`/api/ps`) | Pydantic / 0 Montos | Costo USD |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Ollama Local (`format='json'`) | `qwen2.5vl:7b` (`Q4_K_M`) | **FAILED** | `33.105 ms` | NO | - | `5.28 GiB` RAM / `0.00 GiB` VRAM | FAIL (`VLM_INVALID_RESPONSE`, 3 errores) | `USD 0.000000` |
| Ollama Local (`Structured Outputs`, aislado) | `qwen2.5vl:7b` (`Q4_K_M`) | **OK** | `80.665 ms` | NO | `2365 / 238` (`3.0 tok/s`) | `5.28 GiB` RAM / `0.00 GiB` VRAM | OK / SÍ | `USD 0.000000` |
| Ollama Local (`App E2E + Docker`, Traza 7.1) | `qwen2.5vl:7b` (`Q4_K_M`) | **OK** | `226.118 ms` | NO | `2563 / 264` | `5.28 GiB` RAM / `0.00 GiB` VRAM | OK / SÍ | `USD 0.000000` |
| Gemini Cloud (`Structured Outputs`) | `gemini-3-flash-preview` | **OK** | `2.970 ms` | SÍ | `2064 / 340` | Cloud Managed | OK / SÍ | `USD 0.001469` |

### Conclusiones Clave para las 4 Preguntas de la Sección 7

1. **Sustitución de componentes a costo USD 0:** la barrera forense CPU (OpenCV/EXIF/ELA/SHA-256/blur PII), los embeddings `768d` y el motor CESVI `Decimal` ya operan a `USD 0`; con `LLM_BACKEND=local_ollama` pueden moverse a costo cero por token tareas asíncronas de clasificación o OCR de documentos en servidores dedicados.
2. **Aporte al negocio (privacidad y operación offline):** bajo la Ley 25.326, `local_ollama` garantiza que fotografías, patentes y denuncias no salgan de la red de la aseguradora y funciona como contingencia ante cortes o cuotas cloud sin tocar la liquidación.
3. **Transformación profesional:** operar `qwen2.5vl:7b` (`5.56 GB` en disco) exige controlar cuantización (`Q4_K_M`), ventana `num_ctx=4096` para no agotar `16 GB` de RAM compartida, *cold start* y JSON Schema estricto (`ollama_structured_outputs=True`) para lograr conformidad `100%` con `VlmPerceptionOutput`.
4. **Limitaciones concretas:** sin GPU dedicada (`size_vram=0`), la inferencia en CPU (`3.0 tok/s`, `80.665 ms`) excede ampliamente el SLA interactivo de `6.000 ms`, frente a `gemini-3-flash-preview` (`2.970 ms`, `~USD 1,47` por `1.000` siniestros), justificando una arquitectura híbrida cloud síncrona + SLM local en nodos GPU o colas asíncronas.

---

## Sección 8 · Checklist Final de Rúbrica (`100%`)

- [x] **App Funcionando y Enlaces Verificables (30%):** Frontend en Vercel, Backend/Swagger en Render, Supabase `pgvector`/S3, Upstash Redis e historial progresivo con > 80 commits atómicos.
- [x] **Arquitectura y Stack Técnico Justificado (20%):** Diagrama actualizado, separación quirúrgica IA (`extra="forbid"`, 0 montos) vs. `Decimal` CESVI, Strategy `VLMProviderInterface` y tabla comparativa de stack.
- [x] **Evaluación UX/UI — Nielsen + Usuarios (20%):** 5 heurísticas verificadas (`#1`, `#2`, `#3`, `#5`, `#9`) con capturas desktop/móvil en local y producción.
- [x] **Reflexión Crítica IA Local — SLMs (20%):** `OllamaLocalVLMProvider` funcional y benchmark empírico documentado (`qwen2.5vl:7b` vs. `gemini-3-flash-preview`).
- [x] **Ciberseguridad y Riesgos OWASP (10%):** `LLM01`, `API3`, `Privacidad Ley 25.326` y `API4` implementados, testeados (`14 passed`) y auditados en producción (`17/17 checks OK`).
