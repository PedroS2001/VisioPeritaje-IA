# Auditoría UX/UI, Wireframes 1/2 y Heurísticas de Nielsen — Fase 5 (`VisioPeritaje IA`)

Registro de verificación empírica en navegador real sobre `http://localhost:5173` conectado al backend FastAPI (`http://localhost:8000`) y PostgreSQL 16 + `pgvector` + Redis 7 + MinIO.

---

## 1. Cobertura de Viewports y Estabilidad Técnica

| Viewport / Escenario | Resolución | Resultado | Errores Consola | Errores CORS | Captura Verificada |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Login JWT + Accesos Demo RBAC** | `1440×900` | ✅ OK (`HTTP 200`) | `0` | `0` | `phase5_login_desktop.png` |
| **Bandeja de Siniestros & SLA Art. 56** | `1440×900` | ✅ OK (4 casos + filtros) | `0` | `0` | `phase5_bandeja_sla_desktop.png` |
| **Consola del Perito (Wireframe 2)** | `1440×900` | ✅ OK (`#2026-088412` 1:1) | `0` | `0` | `phase5_consola_perito_wf2.png` |
| **Dashboard FinOps, Antifraude y SLA** | `1440×900` | ✅ OK (`$ 3.385.000` ahorro) | `0` | `0` | `phase5_finops_dashboard.png` |
| **Asistente Móvil + WebP Cliente (WF 1)** | `390×844` | ✅ OK (0 desborde horizontal) | `0` | `0` | `phase5_captura_movil_wf1.png` |

---

## 2. Verificación de las 5 Heurísticas de Nielsen

| Heurística | Requisito del Proyecto | Evidencia Implementada en Código | Resultado Observado en Prueba Real |
| :--- | :--- | :--- | :--- |
| **#1 · Visibilidad del estado del sistema** | Progreso por etapas, estado de conectividad API y proveedor VLM activo | `AppShell` (`api-health-badge`, `active-vlm-badge`), stepper de 4 etapas en `MobileCapturePage`, cabecera operativa en `FinOpsDashboardPage` | Badge `API Conectada · HTTP 200`, `Proveedor VLM: Mock Determinístico`, `Circuit Breaker: CLOSED · Operativo` y barra de progreso `PASO 1 DE 5 · 20% Completado`. |
| **#2 · Coincidencia con el mundo real** | Terminología aseguradora argentina sin jerga cruda ni stack traces | `domain.ts` (`ROLE_LABELS`, `CLAIM_STATUS_LABELS`, `AUDIT_STATUS_LABELS`, `SLA_SEMAPHORE_LABELS`), `CesviAuditPanel`, `ClaimsListPage` | Textos nativos del dominio (*franquicia*, *baremo CESVI*, *paños de pintura*, *destrucción total ≥ 80%*, *Art. 56 Ley 17.418*) y montos formateados en ARS (`$ 1.420.000`). |
| **#3 · Control y libertad del usuario** | Cancelación en curso (`AbortController`) y reemplazo/reinicio de capturas | `client.ts` (`buildCombinedSignal`), `LoginPage`, `ClaimsListPage`, `MobileCapturePage`, `GuidedCamera`, `AdjusterConsolePage`, `<dialog>` nativos | Botón `Cancelar` activo durante requests, botones `Reemplazar foto` / `Quitar` / `Reiniciar captura` en `GuidedCamera`, y cancelación limpia con `Cancelar` en el modal `<dialog>` de ajuste manual sin alterar `#2026-088412`. |
| **#5 · Prevención de errores** | Pre-validación óptica y compresión WebP `1024×1024` en cliente antes de subir | `imageCompressor.ts` (`compressAndValidateImage`), `GuidedCamera`, `CesviAuditPanel` (bloqueo de piezas `RECHAZADO_PIEZA_INTACTA` y `EXCLUIDO_PREEXISTENCIA` + bloqueo `EXC-03`) | Al probar imagen borrosa (`Lapl. 0.4 ≤ 100`), `edge-validation-card` bloqueó el envío (`disabled: true`) con mensaje `Foto Rechazada en Borde — Recapturar`. Al probar imagen nítida (`Lapl. 882.7 > 100`), comprimió `2.09 MB → 30.9 KB` (`-99% peso`, `1024×1024 WebP`). En `#2026-088422`, el botón de aprobación permaneció bloqueado por `EXC-03`. |
| **#9 · Ayuda para reconocer y recuperarse de errores** | Mensajes humanos accionables ante `422`, `429`, `503`, `409`, `401/403` | `ErrorAlert.tsx` (`translateApiError`) integrado en `LoginPage`, `ClaimsListPage`, `MobileCapturePage`, `AdjusterConsolePage`, `FinOpsDashboardPage` y `SystemHealthPage` | Traducción directa de errores HTTP/forenses con acción correctiva sugerida, botón `Reintentar` y `X-Request-ID` discreto sin exponer stack traces. |

---

## 3. Fidelidad a Wireframes 1 y 2

- **Wireframe 1 (`MobileCapturePage` + `GuidedCamera`):** Silueta guía SVG diferenciada en 5 ángulos, pills de luz/distancia/nitidez, tarjeta `VALIDACIÓN EDGE EN DISPOSITIVO`, botón circular de cámara y formulario estructurado de presupuesto de taller.
- **Wireframe 2 (`AdjusterConsolePage` + `DamageCanvas` + `OnboardingCompare` + `CesviAuditPanel`):** Caso `#2026-088412` coincidente 1:1 (`$ 1.420.000` taller, `$ 340.000` baremo CESVI, `- $ 1.080.000 (76%)` sobreprecio, franquicia `- $ 120.000,00`, neto `$ 220.000,00`, ratio DT `2.62%`), 2 Bounding Boxes SVG interactivos (`94%` y `96% Confianza`) sin campos monetarios en la capa IA, y comparativa Alta de Póliza vs. Siniestro con similitud `pgvector 0.04` (y `0.96` en `#2026-088422` / `89.85%` DT en `#2026-088415`).
