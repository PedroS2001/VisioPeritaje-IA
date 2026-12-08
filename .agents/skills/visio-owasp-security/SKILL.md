---
name: visio-owasp-security
description: >-
  Use this skill when implementing or auditing JWT authentication, RBAC,
  PostgreSQL RLS, prompt injection sanitization, Redis rate limiting, HTTP
  security headers, PII masking, or OWASP security tests and pre-deploy checks.
---

# Ciberseguridad OWASP y Privacidad (Ley 25.326)

Controles obligatorios implementados en código para cubrir el 10% de la rúbrica de Ciberseguridad OWASP y blindar el despliegue en producción.

## 1. Los 4 Vectores Obligatorios (Sección 5 de Entrega 2)

1. **Inyección de Prompt (`OWASP LLM01`) — `backend/app/services/vlm/sanitizer.py`:**
   - Todo texto externo (relato del siniestro, OCR de presupuestos, descripciones de taller) se limpia de caracteres de control y marcadores de rol (`### System:`, `<|im_start|>`, `[INST]`, etc.) y se encapsula estrictamente dentro de etiquetas delimitadoras `<untrusted_document_text>...</untrusted_document_text>`.
   - El System Prompt prohíbe obedecer instrucciones provenientes del texto del usuario o de texto visible en imágenes.
   - La salida del VLM se valida siempre contra `VisionDamageAssessmentResponse` (`extra="forbid"`).

2. **Secretos, Exposición de Datos y Aislamiento (`OWASP API3`):**
   - Cero API keys, contraseñas o JWT secrets hardcodeados en código; configuración 12-Factor en `.env` (ignorado por `.gitignore`) y plantilla `.env.example` sin valores reales.
   - Error handler global en `backend/app/main.py` que oculta stack traces crudos de Python/SQL y devuelve errores JSON tipados con `request_id`.
   - **Multi-Tenant y Autorización:** JWT firmado con expiración + RBAC estricto (`TALLER`, `PERITO_AUDITOR`, `GERENTE_ANTIFRAUDE`) + inyección automática de `SET LOCAL app.tenant_id` en PostgreSQL RLS. Un taller jamás puede leer órdenes de otro taller ni el panel antifraude.

3. **Fuga de Privacidad (`Ley 25.326 / GDPR`):**
   - Difuminado de rostros en imágenes (`forensics.py`) antes de almacenar en `evidence-webp/` o enviar a VLMs en la nube.
   - Enmascaramiento mediante regex en logs y prompts de datos personales identificables (DNI, CUIT/CUIL, teléfonos, CBU, emails y patentes de terceros cuando corresponda).

4. **Denegación de Servicio / Billetera (`OWASP API4`) — `backend/app/core/rate_limit.py`:**
   - Rate limiting en Redis por IP y por usuario autenticado retornando `HTTP 429 Too Many Requests` con header `Retry-After` (cuota operativa: máx. 20 siniestros/hora/usuario y throttling en endpoints de análisis IA).
   - Límite duro de payload `<= 15 MB` por archivo, barrera forense CPU a costo USD 0 y tope FinOps `USD 0.025`/siniestro.

## 2. Headers HTTP de Seguridad (`main.py`)

Inyectar middleware de headers en todas las respuestas FastAPI:
- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: DENY`
- `Referrer-Policy: strict-origin-when-cross-origin`
- `Content-Security-Policy` restrictiva acorde a Swagger `/docs` y API JSON.

## 3. Pasos de Verificación

1. Ejecutar `pytest tests/test_security_owasp.py` verificando: neutralización `LLM01`, ausencia de stack traces en `500`, rechazo `401/403` entre roles/tenants, máscara PII y disparo `HTTP 429` al exceder cuota.
2. Ejecutar `python scripts/security_audit_check.py` validando headers HTTP y ausencia de secretos en el repositorio.
3. Antes de cada push, inspeccionar `git diff --cached` buscando claves, tokens o archivos `.env`.
