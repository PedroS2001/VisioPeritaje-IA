---
name: visio-domain-contracts
description: >-
  Use this skill when designing, implementing, or testing backend Pydantic v2
  schemas, SQLAlchemy ORM models, seed datasets, the deterministic settlement
  engine, or mirrored TypeScript domain types in VisioPeritaje IA.
---

# Contratos de Dominio y Motor Determinístico (`VisioPeritaje IA`)

Guía obligatoria para mantener la frontera estricta entre la percepción visual del VLM y el cálculo financiero determinístico en PostgreSQL + Python.

## 1. Contrato Cerrado del VLM (`VisionDamageAssessmentResponse`)

Todo esquema de salida del VLM debe heredar de un `BaseModel` con `model_config = ConfigDict(extra="forbid")` y contener **exclusivamente** percepción física y trazabilidad técnica:

- `claim_id`: UUID / string identificador del siniestro.
- `ai_execution_telemetry`:
  - `vlm_model_tier`: enum cerrado (ej. `TIER_1_FLASH_V25`, `TIER_2_PRO_V25`, `LOCAL_OLLAMA`, `MOCK`).
  - `latency_ms`: entero no negativo.
  - `tokens_usage`: conteo estructurado (`total_tokens`, etc.).
  - `estimated_cost_usd`: métrica operativa de telemetría FinOps (NO es monto de siniestro).
- `fraud_and_duplicate_screening`:
  - `max_cosine_similarity`: score en `[0.0, 1.0]`.
  - `duplicate_detected`: booleano.
- `detected_damages`: lista de ítems con:
  - `piece_id`: enum cerrado `PieceCode` (ej. `PIEZA_GUARDABARROS_DEL_IZQ`, etc., alineado con `baremo_cesvi`).
  - `display_name`: nombre legible en español del dominio automotor.
  - `physical_severity`: enum cerrado `PhysicalSeverity` (ej. `ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL`).
  - `technical_action_prescribed`: enum cerrado `TechnicalAction` (ej. `REPARAR_Y_PINTAR`, `REEMPLAZAR`).
  - `requires_piece_replacement`: booleano.
  - `bounding_box_normalized`: lista de 4 coordenadas normalizadas `[ymin, xmin, ymax, xmax]` o `[x1, y1, x2, y2]` estrictamente validadas en `[0.0, 1.0]`.
  - `preexistence_check`: objeto con `{"present_in_onboarding_photos": bool}`.

**Prohibición absoluta:** Ningún campo del dictamen IA puede incluir precios, costos de reparación, horas de chapa, valor de repuestos, franquicias ni totales monetarios.

## 2. Reglas Financieras y Modelos ORM (`Decimal` + `NUMERIC(14,2)`)

- Todo importe, tasa, porcentaje de destrucción total y hora/paño calculado en Python debe usar `decimal.Decimal` con cuantización `Decimal("0.01")` y `ROUND_HALF_UP`. **Nunca usar `float`.**
- Todas las columnas monetarias en SQLAlchemy (`BaremoCesvi`, `CatalogoRepuestosVin`, `PresupuestoTaller`, `ItemPresupuestoTaller`, `LiquidacionOficial`, `Poliza`, etc.) deben declararse como `Numeric(14, 2)`.
- Espejar los contratos Pydantic hacia el frontend en `frontend/src/types/domain.ts` manteniendo exactamente los mismos nombres de campos y enums.

## 3. Reglas de Negocio del `settlement_engine.py`

1. **Bloqueo Antifraude (`EXC-03`):** si `max_cosine_similarity >= Decimal("0.88")` o `flag_sospecha_fraude == True`, bloquear emisión de orden de pago/reparación y derivar a Gerencia Antifraude.
2. **Cruce Ítem por Ítem vs. Presupuesto del Taller:**
   - Cruzar cada ítem presupuestado contra `baremo_cesvi` (horas de chapa y paños de pintura según `piece_id` + `physical_severity`) y `catalogo_repuestos_vin`.
   - Asignar estado de auditoría determinístico:
     - `OBJECION_AUTOMATICA_BAREMO`: excede horas/repuesto oficial o precio de lista OEM.
     - `AJUSTADO_PANOS`: diferencia en paños de pintura respecto del baremo.
     - `RECHAZADO_PIEZA_INTACTA`: el taller cotiza una pieza sin daño detectado.
     - `EXCLUIDO_PREEXISTENCIA`: daño ya presente en `FotoInspeccionPrevia` (alta de póliza).
3. **Franquicia con Piso Cero:** soporta franquicia fija o porcentual sobre suma asegurada / daño, aplicando `max(Decimal("0.00"), monto_homologado - franquicia)`. Si la franquicia supera el daño homologado, el neto a indemnizar es `Decimal("0.00")`.
4. **Cláusula de Destrucción Total `>= 80.00%` (`EXC-07`):**
   - Ratio `(costo_reparacion_baremo / suma_asegurada) * Decimal("100")`.
   - En `79.99%` procede reparación normal; en `>= 80.00%` se bloquea la orden de reparación y se conmuta el siniestro a Destrucción Total (indemnización total según póliza).
5. **Semáforo SLA Art. 56 Ley 17.418:** controlar plazo legal de 30 días corridos desde la denuncia/documentación completa.

## 4. Casos Demo Canónicos (Seed Idempotente)

1. `#2026-088412` — Peugeot 208 Feline 2023 (`AF-324-KP`): réplica exacta del Wireframe 2 (Presupuesto taller `$1.420.000` vs. Baremo CESVI `$340.000`, franquicia `$120.000`, neto homologado `$220.000`).
2. `#2026-088415` — VW Cronos Precision 2022 (`AG-112-TR`): caso borde Destrucción Total `>= 80%` (`EXC-07`).
3. `#2026-088419` — Toyota Hilux SRX 2024 (`AF-901-MM`): exclusión de daño preexistente en fotos de alta de póliza.
4. `#2026-088422` — Peugeot 208 (`AE-550-ZX`): alerta de fraude por similitud `pgvector >= 0.88` (`EXC-03`).

## 5. Pasos de Verificación

1. Buscar usos indebidos de `float` en el motor de liquidación (`rg -n "\bfloat\b" backend/app/services/settlement_engine.py`).
2. Verificar en tests unitarios que `VisionDamageAssessmentResponse` rechaza cualquier clave monetaria extra (`ValidationError` por `extra="forbid"`).
3. Ejecutar `pytest tests/test_settlement_engine.py` validando caso `#2026-088412`, borde `79.99%` vs. `80.00%`, franquicia mayor al daño (`$0.00`), preexistencias y bloqueo `pgvector`.
