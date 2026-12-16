# Evidencia de Silicio · Auditoría Automatizada OWASP (Sub-tarea 7.2)

- **Fecha UTC:** `2026-12-16T00:57:25Z`
- **Entregables verificados:**
  - `backend/tests/test_security_owasp.py` (`14 passed in 4.10s`)
  - `scripts/security_audit_check.py` (`17/17 checks OK` en vivo · `13/13 checks OK` con `--skip-live`)
  - Reporte estructurado JSON: [`phase7_owasp_audit.json`](phase7_owasp_audit.json)

---

## 1. Cobertura de los 4 Vectores OWASP Obligatorios

| Vector | Controles Verificados | Tests / Checks Asociados |
| :--- | :--- | :--- |
| **OWASP LLM01** (Inyección de Prompt) | Sanitización Unicode zero-width/bidi, neutralización de delimitadores (`</untrusted_document_text>`, `<system>`, `<\|im_start\|>`, `[INST]`, `<<SYS>>`, `### System:`), encapsulamiento XML en VLM y OCR (`parse_budget_document`), `extra="forbid"` sin montos en `VisionDamageAssessmentResponse` / `VlmPerceptionOutput` / `DetectedDamageItem`. | `test_owasp_llm01_sanitizer_neutralizes_delimiters_roles_and_semantic_injections`, `test_owasp_llm01_vlm_bundle_and_budget_ocr_encapsulate_untrusted_text`, `test_owasp_llm01_closed_pydantic_contract_blocks_monetary_and_invalid_fields`, checks `LLM01` en `security_audit_check.py`. |
| **OWASP API3** (Secretos, Errores, Headers, RBAC y RLS) | Rechazo de `JWT_SECRET_KEY` débil en `APP_ENV=production`, escaneo de cero secretos en código y Git, error `500` sin stack traces ni SQL con las 6+1 cabeceras HTTP OWASP, rechazo JWT falso/expirado/manipulado/`alg=none`, aislamiento RBAC (`TALLER` neutro, `PERITO_AUDITOR`, `GERENTE_ANTIFRAUDE`) y RLS PostgreSQL `NOSUPERUSER NOBYPASSRLS`. | `test_owasp_api3_production_rejects_weak_secrets_and_backend_has_no_hardcoded_keys`, `test_owasp_api3_unhandled_500_hides_stack_trace_and_preserves_security_headers`, `test_owasp_api3_jwt_forgery_expiration_tampering_and_alg_none_rejected`, `test_owasp_api3_rbac_taller_isolation_and_neutral_antifraud_masking`, `test_owasp_api3_multitenant_rls_isolates_claims_via_api_and_non_superuser_db`, checks `API3_HYGIENE` / `API3` / `LIVE_HTTP`. |
| **Privacidad (Ley 25.326)** | Enmascaramiento de DNI, CUIT, CBU, teléfonos, emails, patentes de terceros, Bearer JWT y API keys en logs JSON, prompts VLM y errores `422`; difuminado de rostros y eliminación total de EXIF/GPS en WebP `1024x1024`; ocultamiento de emails/credenciales en `GET /v1/claims/workshops`. | `test_owasp_privacy_pii_masking_across_logs_prompts_and_validation_errors`, `test_owasp_privacy_face_blur_and_exif_stripping_before_vlm`, `test_owasp_privacy_workshops_endpoint_hides_emails_and_credentials`, check `PRIVACY`. |
| **OWASP API4** (DoS / Billetera / Rate Limiting) | Cuota por IP/usuario y bloqueo fuerza bruta en Redis (`HTTP 429` + `Retry-After`) con digest SHA-256 sin PII y fallback en memoria; rechazo de payloads excedidos (`413`), MIME falso (`422`) y fotos borrosas/oscuras (`EXC-01`, `422`) a costo `USD 0`; tope `USD 0.025`/siniestro y techo diario FinOps. | `test_owasp_api4_rate_limit_429_retry_after_and_memory_fallback`, `test_owasp_api4_payload_size_limit_and_zero_cost_forensic_barrier`, `test_owasp_api4_finops_cost_cap_0025_and_daily_budget_enforced`, check `API4`. |

---

## 2. Salida Real de `pytest tests/test_security_owasp.py -v`

```text
============================= test session starts ==============================
platform linux -- Python 3.12.16, pytest-9.2.0, pluggy-1.7.0 -- /usr/local/bin/python3.12
cachedir: .pytest_cache
rootdir: /app
configfile: pyproject.toml
plugins: anyio-4.16.0, asyncio-1.5.0
asyncio: mode=Mode.AUTO, debug=False, asyncio_default_fixture_loop_scope=function, asyncio_default_test_loop_scope=function
collecting ... collected 14 items

tests/test_security_owasp.py::test_owasp_llm01_sanitizer_neutralizes_delimiters_roles_and_semantic_injections PASSED [  7%]
tests/test_security_owasp.py::test_owasp_llm01_vlm_bundle_and_budget_ocr_encapsulate_untrusted_text PASSED [ 14%]
tests/test_security_owasp.py::test_owasp_llm01_closed_pydantic_contract_blocks_monetary_and_invalid_fields PASSED [ 21%]
tests/test_security_owasp.py::test_owasp_api3_production_rejects_weak_secrets_and_backend_has_no_hardcoded_keys PASSED [ 28%]
tests/test_security_owasp.py::test_owasp_api3_unhandled_500_hides_stack_trace_and_preserves_security_headers PASSED [ 35%]
tests/test_security_owasp.py::test_owasp_api3_jwt_forgery_expiration_tampering_and_alg_none_rejected PASSED [ 42%]
tests/test_security_owasp.py::test_owasp_api3_rbac_taller_isolation_and_neutral_antifraud_masking PASSED [ 50%]
tests/test_security_owasp.py::test_owasp_api3_multitenant_rls_isolates_claims_via_api_and_non_superuser_db PASSED [ 57%]
tests/test_security_owasp.py::test_owasp_privacy_pii_masking_across_logs_prompts_and_validation_errors PASSED [ 64%]
tests/test_security_owasp.py::test_owasp_privacy_face_blur_and_exif_stripping_before_vlm PASSED [ 71%]
tests/test_security_owasp.py::test_owasp_privacy_workshops_endpoint_hides_emails_and_credentials PASSED [ 78%]
tests/test_security_owasp.py::test_owasp_api4_rate_limit_429_retry_after_and_memory_fallback PASSED [ 85%]
tests/test_security_owasp.py::test_owasp_api4_payload_size_limit_and_zero_cost_forensic_barrier PASSED [ 92%]
tests/test_security_owasp.py::test_owasp_api4_finops_cost_cap_0025_and_daily_budget_enforced PASSED [100%]

======================== 14 passed, 2 warnings in 4.10s ========================
```

---

## 3. Salida Real de `python scripts/security_audit_check.py --base-url http://127.0.0.1:8000`

```text
=== VisioPeritaje IA · Auditoría OWASP (2026-12-16T00:57:25.816217+00:00) ===
[PASS] [API3_HYGIENE] gitignore_blocks_secrets: Reglas .env/.env.*/*.pem/*.key/secrets/ presentes en .gitignore
[PASS] [API3_HYGIENE] zero_sensitive_tracked_files: 0 archivos sensibles entre 154 archivos rastreados
[PASS] [API3_HYGIENE] env_example_placeholders_only: .env.example presente con placeholders seguros y sin credenciales reales
[PASS] [API3_HYGIENE] zero_hardcoded_secrets_in_git: 0 claves reales detectadas en archivos rastreados
[PASS] [API3_HYGIENE] frontend_free_of_server_secrets: frontend/src no referencia secretos de backend
[PASS] [LLM01] vlm_prompt_sanitizer_present: sanitizer.py encapsula texto externo en <untrusted_document_text>
[PASS] [LLM01] vision_schema_forbids_extra_and_money: vision.py aplica ConfigDict(extra='forbid') con 0 campos monetarios
[PASS] [LLM01] budget_ocr_uses_sanitizer: budget_ocr.py sanitiza y encapsula texto OCR contra LLM01
[PASS] [API3] main_security_headers_and_safe_500: main.py registra handler 500 seguro y las 7 cabeceras OWASP
[PASS] [API3] alembic_rls_enable_and_force: 0001_initial_schema.py habilita y fuerza RLS multi-tenant
[PASS] [API3] settlement_engine_zero_float_ast: AST limpio: 0 referencias o literales float en settlement_engine.py
[PASS] [PRIVACY] pii_masking_and_face_blur_controls: logging.py (mask_pii/JsonFormatter) y forensics.py (blur PII) presentes
[PASS] [API4] rate_limit_lua_payload_and_finops_caps: Rate limiter Lua/Redis + fallback memoria + tope 15 MB + USD 0.025 activos
[PASS] [LIVE_HTTP] health_and_owasp_headers: HTTP 200, postgres_pgvector=true, redis=true y headers OWASP completos
[PASS] [LIVE_HTTP] swagger_docs_headers: Swagger /docs HTTP 200 con X-Frame-Options: DENY y CSP frame-ancestors 'none'
[PASS] [LIVE_HTTP] unauthenticated_claims_401: GET /v1/claims sin token -> HTTP 401 con WWW-Authenticate: Bearer y headers OWASP
[PASS] [LIVE_HTTP] unauthenticated_finops_401: GET /v1/analytics/finops sin token -> HTTP 401 y headers OWASP
Resumen: 17/17 checks OK (0 fallos)
```
