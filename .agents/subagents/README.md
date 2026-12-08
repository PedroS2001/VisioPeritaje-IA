# Perfiles de Subagentes — VisioPeritaje IA

En Antigravity los subagentes custom se registran por sesión mediante `define_subagent` y se lanzan con `invoke_subagent`. Esta carpeta versiona los **prompts y parámetros exactos** para instanciarlos de forma consistente durante toda la Fase 2.

## Catálogo de Subagentes

| Subagente | Tipo | Herramientas | Cuándo usarlo |
| :--- | :--- | :--- | :--- |
| **`red-team-auditor`** | Custom ([red-team-auditor.md](./red-team-auditor.md)) | Read-only (`EnableWriteTools: false`) | Al cerrar Fases **1, 3, 4 y 6** para auditar arquitectura, `Decimal` vs. `float`, RLS/RBAC y OWASP con contexto limpio. |
| **`edge-test-engineer`** | Custom ([edge-test-engineer.md](./edge-test-engineer.md)) | Escritura y ejecución (`EnableWriteTools: true`) | En Fases **2.2, 3.3, 3.4, 4.3 y 6.2** para construir y ejecutar suites de tests de borde y resiliencia. |
| **`browser`** | Nativo Antigravity | Webview interactivo (`Model: "flash"`) | En Fases **5 y 7.2** junto con la skill `visio-ux-nielsen` para probar flujos en desktop/`390x844`, validar consola/CORS y capturar evidencia. |
| **`research`** | Nativo Antigravity | Read-only | Para consultar secciones específicas de `docs/Expediente_Completo_VisioPeritaje_IA.md` sin cargar 1.800+ líneas en el contexto principal. |

## Anti-patrón a Evitar

- **No dividir codificación de Frontend y Backend en subagentes paralelos** mientras los contratos Pydantic (`backend/app/schemas/`) y TypeScript (`frontend/src/types/domain.ts`) estén evolucionando. Los contratos deben mantenerse sincronizados en commits atómicos desde el agente principal; los subagentes custom se reservan para **auditoría independiente** y **testing de casos borde**.
