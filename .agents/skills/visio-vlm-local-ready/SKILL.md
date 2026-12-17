---
name: visio-vlm-local-ready
description: >-
  Use this skill when implementing or testing VLMProviderInterface adapters
  (Gemini, local Ollama, Mock), the resilient analyze-damage orchestrator,
  Circuit Breaker/DLQ logic, or the empirical Ollama local benchmark.
---

# Plano de IA "Local-Ready", Resiliencia y Benchmark SLM

Guía para operar el plano de inferencia multimodal de VisioPeritaje IA con proveedores intercambiables, tolerancia a fallos y evaluación empírica de modelos locales.

## 1. Patrón Strategy (`VLMProviderInterface`)

- Definir interfaz común en `backend/app/services/vlm/base.py` que reciba imagen WebP `1024x1024` + contexto sanitizado y retorne siempre `VisionDamageAssessmentResponse` (validado con Pydantic, cero campos monetarios) más telemetría (`latency_ms`, `tokens_usage`, `estimated_cost_usd`).
- Conmutar proveedor exclusivamente mediante variable de entorno `LLM_BACKEND` (`gemini` | `local_ollama` | `mock`) sin tocar rutas ni el motor determinístico:
  - `gemini_provider.py`: **Tier 1 (`gemini-3.5-flash`) y Tier 2 (`gemini-3.5-flash-lite`)** por defecto (parametrizable vía `GEMINI_MODEL_TIER1` / `GEMINI_MODEL_TIER2`), usando Structured Outputs JSON nativo y conteo real de tokens/USD.
  - `ollama_provider.py`: llamadas asíncronas vía `httpx` contra `/api/chat` de Ollama local (ej. `qwen2.5-vl`, `gemma3`, `llama3.2-vision`) forzando salida JSON y parseo estricto Pydantic.
  - `mock_provider.py`: determinístico para CI y tests automatizados sin consumir cuota externa.

## 2. Orquestación Resiliente y FinOps (`backend/app/services/vlm/orchestrator.py`)

1. **Timeouts explícitos:** conexión `2.000 ms`, lectura `6.000 ms`.
2. **Tope FinOps por siniestro:** si el acumulado supera `USD 0.025`/siniestro o se alcanza el techo diario en Redis, abortar inferencia externa y derivar con estado `EXCESO_CUOTA_TOKENS` (o degradar Tier 2 -> Tier 1 según umbral).
3. **Reintentos (`EXC-04`):** ante errores transitorios (`HTTP 429`, `5xx`, timeout), usar `tenacity` con **máximo 3 reintentos** y **Exponential Backoff + Full Jitter**:
   `Wait = min(8s, 2^n * 0.5s + rand(0, 1s))`.
4. **Circuit Breaker y DLQ (`EXC-05`):**
   - Contar fallos consecutivos en Redis (con fallback seguro en memoria si Redis no está disponible en tests).
   - Al alcanzar **5 fallos consecutivos en 30 s**, abrir Circuit Breaker: intentar failover si está configurado o encolar en Redis Dead Letter Queue (`dlq:vlm_failed`) y derivar a peritaje humano manual preservando el SLA de 30 días (Art. 56 Ley 17.418).

## 3. Protocolo de Benchmark IA Local (Sección 7 de Entrega 2)

El script `scripts/benchmark_local_ollama.py` debe ejecutar un caso real con `LLM_BACKEND=local_ollama` (y comparativa contra `gemini` o métricas registradas) capturando evidencia reproducible para las 4 preguntas obligatorias de la rúbrica (20%):

1. **Sustitución de componentes (costo USD 0):** qué llamadas (ej. clasificación preliminar de piezas, OCR de presupuestos, triaje de relatos) corren local a costo cero por token.
2. **Aporte al negocio:** operación on-premise / offline para aseguradoras y privacidad estricta de fotos/patentes sin salir de la red corporativa.
3. **Transformación profesional:** gestión real de VRAM, cuantización (`Q4_K_M` / `Q8_0`), ventana de contexto y estabilidad de JSON estructurado en SLMs.
4. **Limitaciones concretas:** trade-offs medidos de latencia (`ms`), memoria y degradación en detección de pliegues complejos frente a Gemini Cloud.

## 4. Pasos de Verificación

1. Ejecutar `pytest tests/test_vlm_resilience.py` simulando `HTTP 429` (reintentos con backoff) y 5 fallos consecutivos (apertura de Circuit Breaker + encolado en `dlq:vlm_failed`).
2. Confirmar conmutación limpia `LLM_BACKEND=mock` vs `gemini` vs `local_ollama` sin cambios en `settlement_engine.py`.
3. Ejecutar `python scripts/benchmark_local_ollama.py` y guardar la salida real (latencia en `ms`, validez Pydantic JSON y hardware/modelo usado) en `docs/evidencia_entrega_2/`.
