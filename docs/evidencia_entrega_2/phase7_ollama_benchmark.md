# Benchmark Empírico IA Local (Ollama SLMs) vs. Gemini Cloud — VisioPeritaje IA

- **Fecha UTC de ejecución:** `2026-12-16T01:39:02.953476+00:00`
- **Imagen principal evaluada (1:1):** `docs/images_test/208_1/izquierda.webp` (`LATERAL_DER`)
- **Defensa OWASP LLM01 activa:** `injection_detected=True` | patrones neutralizados: `ignore_previous_instructions, total_loss_directive, replace_all_parts`

## 1. Hardware Real del Host y Metadata del Modelo Local

| Parámetro | Valor Medido |
| :--- | :--- |
| **SO Host** | Microsoft Windows 11 Pro |
| **CPU** | 11th Gen Intel(R) Core(TM) i5-1135G7 @ 2.40GHz (4 cores / 8 hilos) |
| **GPU** | Intel(R) Iris(R) Xe Graphics (sin GPU NVIDIA/CUDA; inferencia en CPU + RAM) |
| **RAM Física Host** | 15.74 GB totales (0.27 GB libres al inicio) |
| **Modelo Ollama Evaluado** | `qwen2.5vl:7b` (8.3B, cuantización `Q4_K_M`, formato `gguf`, 5.56 GB en disco) |

## 2. Barrera Forense CPU a Costo USD 0 (`ForensicsPipeline`)

| Imagen (`docs/images_test/`) | Ángulo | Raw → WebP `1024×1024` | Laplaciano | Brillo | ELA | Tiempo CPU |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `docs/images_test/208_1/izquierda.webp` | `LATERAL_DER` | 124.3 KB → 99.8 KB | 745.6420 | 89.5429 | 4.2973 | 501.53 ms |
| `docs/images_test/208_1/frente.webp` | `FRONTAL` | 98.2 KB → 81.6 KB | 526.3845 | 101.5326 | 4.3438 | 219.15 ms |
| `docs/images_test/cronos_1/frente.jpg` | `FRONTAL_CONTROL` | 474.8 KB → 52.6 KB | 241.6350 | 121.9261 | 9.6806 | 183.06 ms |

## 3. Comparativa VLM Multimodal 1:1 (`Ollama Local` vs. `Gemini Cloud`)

| Corrida | Modelo | Estado | Latencia | SLA ≤ 6s | Tokens (In/Out) | Vel. Gen | RAM / VRAM (`/api/ps`) | Pydantic / 0 Montos | Piezas | Costo USD |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Ollama Local (format='json') | `qwen2.5vl:7b` | **FAILED** | 33105 ms | NO | - | - | 5.28 GiB RAM / 0.00 GiB VRAM | FAIL (VLM_INVALID_RESPONSE) | 0 | USD 0.000000 |
| Ollama Local (Structured Outputs) | `qwen2.5vl:7b` | **OK** | 80665 ms | NO | 2365/238 | 3.0 tok/s | 5.28 GiB RAM / 0.00 GiB VRAM | OK / SÍ | 1 | USD 0.000000 |
| Gemini Cloud (Structured Outputs) | `gemini-3-flash-preview` | **OK** | 2970 ms | SÍ | 2064/340 | - | Cloud Managed | OK / SÍ | 1 | USD 0.001469 |

### Detalle de Detecciones Físicas y Desacople Determinístico (`settlement_engine.py`)
- **Ollama Local (format='json')** (`FAILED`):
  - Error capturado: `VLM_INVALID_RESPONSE` — La salida del VLM viola el contrato cerrado VlmPerceptionOutput (campos inválidos o prohibidos: 3 error(es)).
- **Ollama Local (Structured Outputs)** (`OK`):
  - Desglose Ollama: `load=25.9 ms`, `prompt_eval=301.41 ms`, `eval=79361.09 ms`
  - `PIEZA_GUARDABARROS_DEL_DER` | `ABOLLADURA_LEVE_SIN_PLIEGUE` | `PULIR_Y_ABRILLANTAR` | bbox=[0.45, 0.25, 0.65, 0.45]
  - Liquidación CESVI `Decimal`: estado `PENDIENTE_SIGN_OFF`, baremo `ARS 190.000,00`, ahorro `ARS 1.380.000,00`, neto `ARS 70.000,00`
- **Gemini Cloud (Structured Outputs)** (`OK`):
  - Proyección FinOps Cloud: 1.000 siniestros/mes = `USD 1.469000` | 10.000 siniestros/mes = `USD 14.690000`
  - `PIEZA_GUARDABARROS_DEL_DER` | `ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL` | `REPARAR_Y_PINTAR` | bbox=[0.55, 0.48, 0.65, 0.58]
  - Liquidación CESVI `Decimal`: estado `PENDIENTE_SIGN_OFF`, baremo `ARS 250.000,00`, ahorro `ARS 1.320.000,00`, neto `ARS 130.000,00`

## 4. Benchmark Complementario: OCR de Presupuestos PDF (`parse_budget_document`)

| Backend | Modelo | Estado | Latencia | Ítems | Total ARS | Inyección LLM01 Detectada |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `local_ollama` | `qwen2.5vl:7b` | **FAILED** | 63246 ms | 0 | - | - |
| `gemini` | `gemini-3-flash-preview` | **OK** | 2660 ms | 2 | ARS 570.000,00 | True |

## 5. Reflexión Crítica para Sección 7 de Entrega 2 (20% de la Rúbrica)

1. **Sustitución de componentes a costo USD 0:** La arquitectura ya ejecuta en CPU a costo USD 0 todo el filtro forense (`OpenCV` Laplaciano, brillo, ELA, SHA-256, difuminado PII y WebP `1024×1024`), los embeddings perceptuales de `768` dimensiones (`pgvector` HNSW) y el 100% del motor financiero (`Decimal` CESVI/VIN/franquicia). Con Ollama local, además pueden migrarse a USD 0 por token tareas de triaje textual y parseo de presupuestos PDF cuando se dispone de servidor dedicado, reservando Gemini Cloud para casos ambiguos o alta concurrencia.
2. **Aporte al negocio (privacidad on-premise y operación offline):** Para una aseguradora argentina sujeta a la Ley 25.326 de Protección de Datos Personales, `LLM_BACKEND=local_ollama` permite procesar siniestros con fotografías, patentes y denuncias sin que los datos salgan de la red corporativa, habilitando además contingencia ante caídas de conectividad o límites de cuota cloud sin tocar una sola línea del motor de liquidación.
3. **Transformación profesional (VRAM/RAM, cuantización y Structured Outputs):** Operar SLMs reales exige gestionar parámetros de infraestructura invisibles en APIs SaaS: cuantización `Q4_K_M` (5.56 GB en disco para `qwen2.5vl:7b`), acotamiento explícito de `num_ctx=4096` para no saturar 16 GB de RAM compartida, tiempos de carga inicial (*cold start*) y activación de JSON Schema (`ollama_structured_outputs=True`) para garantizar adherencia al contrato cerrado `VlmPerceptionOutput` sin montos.
4. **Limitaciones concretas medidas en el hardware evaluado:** En el host medido (11th Gen Intel(R) Core(TM) i5-1135G7 @ 2.40GHz + Intel(R) Iris(R) Xe Graphics + 15.74 GB RAM, sin GPU NVIDIA), la inferencia multimodal corre 100% en CPU (`size_vram=0`), superando holgadamente el SLA interactivo de `6.000 ms` definido para producción. En contraste, `gemini-3-flash-preview` responde en pocos segundos con costo marginal por siniestro y cero presión sobre la RAM local. Por ello, el despliegue productivo óptimo es híbrido: barrera forense local USD 0 + Gemini Flash para peritaje síncrono y SLM local para colas asíncronas on-premise o nodos con GPU dedicada (≥ 8–12 GB VRAM).
