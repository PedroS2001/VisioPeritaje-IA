# Plan de Implementación — Iteración 7.3: Benchmark Empírico IA Local (`Ollama` SLMs) vs. Gemini Cloud

Plan exclusivo para completar la sub-tarea **7.3** de `docs/PLAN_FASE_2.md` y producir la evidencia empírica de la **Sección 7 de Entrega 2 (20% de la rúbrica)**.

---

## 1. Relevamiento de Hardware y Selección del Modelo Local

Relevamiento real del host Windows donde corre el entorno local:
- **CPU:** Intel Core i5-1135G7 @ 2.40 GHz (4 cores físicos / 8 hilos lógicos)
- **GPU:** Intel Iris Xe Graphics integrada (sin GPU NVIDIA/CUDA → inferencia ejecutada en **CPU + RAM**)
- **Memoria:** 16 GB RAM totales (~2.5 GB libres con Docker Desktop y el stack activo; ~6–7 GB disponibles optimizando procesos)
- **Runtime Local:** Ollama `0.40.21` (en caché previa figuran `qwen2.5vl:7b` [5.97 GB] y `llama3.1:8b` [4.92 GB])

| Rol en el Benchmark | Modelo | Tamaño disco / RAM aprox. | Justificación técnica para este PC |
| :--- | :--- | :---: | :--- |
| **VLM Principal (adaptado y disponible offline)** | **`qwen2.5vl:7b`** (`8.3B`, `Q4_K_M`) | 5.97 GB disco / ~5.17 GiB RAM (`num_ctx=4096`) | Ya descargado en caché local de Ollama (`OLLAMA_MODEL=qwen2.5vl:7b` en `.env`), soporta visión + bounding boxes + español + JSON. Se eligió inicialmente evaluar `qwen2.5vl:3b` (~3.2 GB), pero `ollama pull qwen2.5vl:3b` quedó bloqueado por verificación TLS (`x509: certificate signed by unknown authority`), por lo que el benchmark se ejecuta 100% en vivo sobre `qwen2.5vl:7b` acotando `num_ctx=4096` en CPU (`size_vram=0`) para medir también la presión real de memoria. |
| **Referencia Cloud** | **`gemini-3-flash-preview`** | Cloud API | Baseline productivo actual vía `GeminiVLMProvider`. |

---

## 2. Dataset de Imágenes Reales (`docs/images_test/`)

1. **Caso principal (daño real visible — Peugeot 208, alineado al caso `#2026-088412`):**
   - `docs/images_test/208_1/izquierda.webp` → abolladura clara en guardabarros delantero derecho junto a la óptica (foto principal para la comparativa controlada 1:1 entre `local_ollama` y `gemini`).
   - `docs/images_test/208_1/frente.webp` → abolladura visible en capot junto al emblema.
2. **Control opcional de falsos positivos (vehículo intacto):**
   - `docs/images_test/cronos_1/frente.jpg` → vehículo intacto en concesionario para medir la Barrera Forense CPU y falsos positivos.
3. **Barrera Forense CPU obligatoria (USD 0):** todas las imágenes pasan primero por `ForensicsPipeline.process_image()` (`backend/app/services/forensics.py`) para validar nitidez Laplaciana (`> 100`), brillo (`> 30`), ELA, SHA-256 y normalización WebP `1024×1024`.

---

## 3. Cambios Técnicos Previstos

### Paso 1 · Soporte Opcional de Structured Outputs (JSON Schema) y `num_ctx` en `OllamaLocalVLMProvider`
- **`backend/app/core/config.py`:** agregar `ollama_structured_outputs: bool = False` y `ollama_num_ctx: int | None = None`.
- **`.env.example`:** agregar `OLLAMA_STRUCTURED_OUTPUTS=false`.
- **`backend/app/services/vlm/ollama_provider.py`:** mantener `"format": "json"` por defecto (retrocompatibilidad 100% con tests existentes) y, cuando `ollama_structured_outputs=True`, enviar en `"format"` el JSON Schema cerrado de `VlmPerceptionOutput` (`additionalProperties: false`, enums cerrados `PieceCode`, `PhysicalSeverity`, `TechnicalAction`, `bounding_box_normalized` de 4 elementos, cero campos monetarios). Además, cuando `ollama_num_ctx` está definido, enviarlo en `options["num_ctx"]` para acotar la KV cache en CPU/RAM limitada.
- **`backend/tests/test_vlm_providers.py`:** agregar test unitario verificando el esquema enviado cuando `ollama_structured_outputs=True` y `ollama_num_ctx=4096`.

### Paso 2 · Script Reproducible `scripts/benchmark_local_ollama.py`
- Compatible con ejecución directa en el contenedor `visio-backend` (`PYTHONPATH=/workspace/backend`) conectando a Ollama en `http://host.docker.internal:11434` y leyendo hardware del host vía variables de entorno (`BENCH_HOST_*`) o `--host-specs-json`.
- **Etapas ejecutadas:**
  1. Pre-chequeo Ollama (`/api/tags`, `/api/show`) y registro de hardware del host.
  2. Barrera Forense CPU (USD 0) sobre `docs/images_test/208_1/izquierda.webp`, `docs/images_test/208_1/frente.webp` y `docs/images_test/cronos_1/frente.jpg`.
  3. Construcción de `SanitizedPromptBundle` (`OWASP LLM01`, incluyendo directiva maliciosa neutralizada en `<untrusted_document_text>`).
  4. Benchmark VLM Local (`OllamaLocalVLMProvider` con `qwen2.5vl:7b` y `num_ctx=4096` sobre `izquierda.webp` para no desbordar la RAM en CPU): corrida en modo `"format": "json"` y corrida en modo Structured Outputs JSON Schema, capturando latencia total (`ms`), `load_duration_ms`, `prompt_eval_duration_ms`, `eval_duration_ms`, `tokens/s`, RAM/VRAM en `/api/ps`, cumplimiento SLA `6.000 ms`, validez Pydantic `VlmPerceptionOutput` (0 campos monetarios) y costo `USD 0.000000`.
  5. Benchmark VLM Cloud (`GeminiVLMProvider` con `gemini-3-flash-preview`) sobre exactamente el mismo `VLMAnalysisRequest`, midiendo latencia, tokens, costo USD en `Decimal` y proyección FinOps mensual (1.000 y 10.000 siniestros).
  6. Prueba de desacople Local-Ready pasando las detecciones válidas al motor determinístico puro `compute_deterministic_settlement()` (`Decimal`, Baremo CESVI + OEM VIN Peugeot 208).
  7. Benchmark OCR de presupuestos (`parse_budget_document()` sobre PDF generado en memoria con `fpdf2` + prompt injection LLM01) comparando `local_ollama` (`qwen2.5vl:7b` ya caliente en RAM) vs. `gemini`.
- **Salidas generadas (sin maquillar ningún resultado):**
  - `docs/evidencia_entrega_2/phase7_ollama_benchmark.json`
  - `docs/evidencia_entrega_2/phase7_ollama_benchmark.md` (incluyendo respuestas empíricas a las 4 preguntas obligatorias de la Sección 7 de la rúbrica).

---

## 4. Verificación, Higiene y Cierre Co-Work

1. Rebuild `backend` y ejecución de `ruff check app tests alembic` y `pytest tests/test_vlm_providers.py tests/test_vlm_resilience.py tests/test_budget_ocr.py -v`.
2. Ejecución de `scripts/benchmark_local_ollama.py` en vivo y verificación de `python scripts/security_audit_check.py --skip-live` (`13/13 checks OK`).
3. Actualización de `docs/PLAN_FASE_2.md` (`[x] 7.3`), registro de la Iteración #41 en `docs/bitacora_cowork_fase2.md` y commits atómicos sin tocar archivos ajenos ni `.env`.
