---
name: visio-bitacora-commit
description: >-
  Use this skill when the user asks to log completed work in
  docs/bitacora_cowork_fase2.md following Punto 7 (Evidencia de Co-Work) of
  docs/CoWork_2027_Guia.docx and create atomic Conventional Commits
  (e.g., "registra en la bitácora y haz commit", "anota lo hecho en la
  bitácora", "commitea y registra en bitácora", "documenta esta iteración
  y commitea"). Focused on rapid iteration closure with Git hygiene and
  authentic Co-Work traceability, distinct from visio-cowork-delivery which
  covers the full sub-task verification and Entrega 2 silicon evidence
  checklist.
---

# Registro en Bitácora (`Punto 7 · Evidencia de Co-Work`) y Commit Atómico

Procedimiento estandarizado para documentar iteraciones de desarrollo en [bitacora_cowork_fase2.md](../../../docs/bitacora_cowork_fase2.md) cumpliendo estrictamente con el **Punto 7 (`07 · EVIDENCIA DE CO-WORK`)** de [CoWork_2027_Guia.docx](../../../docs/CoWork_2027_Guia.docx) y registrar cambios en Git siguiendo las convenciones del repositorio.

## Principios Obligatorios de Evidencia Co-Work (Punto 7)

1. **Criterio de selección (sin relleno):** no volcar transcripciones enteras sin filtro; registrar evidencia representativa que permita reconstruir cada decisión importante.
2. **Honestidad estricta:** **nunca inventar prompts, conversaciones, resultados ni verificaciones a posteriori**. Utilizar únicamente los prompts, herramientas, modelos y pruebas reales observados en la sesión (si faltan datos de una sesión previa, pedir aclaración al usuario).
3. **Privacidad y seguridad:** nunca incluir credenciales, API keys, secretos del entorno ni datos personales reales (alineado a Ley 25.326 y OWASP API3).
4. **Sin rechazos artificiales:** clasificar la decisión humana según lo ocurrido de forma natural (`Acepté`, `Modifiqué` o `Rechacé`).

## Flujo de Ejecución (6 Pasos)

### 1. Inspección del Repositorio

Ejecutar en la raíz del repositorio:

```bash
git status -s
git diff --stat
git log --oneline -n 5
```

Determinar el escenario de trabajo:
- **Escenario A (cambios pendientes):** existen archivos modificados o nuevos del trabajo reciente sin commitear.
- **Escenario B (ya commiteado):** el working tree funcional ya está limpio/commiteado (consultar `git show --stat HEAD` o el rango de commits indicado) y solo falta registrar la iteración en la bitácora.

### 2. Higiene de Git y Control de Alcance

Antes de hacer staging:
- **Prohibido** usar `git add -A` o `git add .` si existen archivos ajenos al cambio o artefactos temporales.
- **Bloquear siempre:** `.env`, credenciales o API keys, `node_modules/`, `.venv/`, `dist/`, `__pycache__/`, y binarios temporales no solicitados (`*.webp`, `*.png`, `*.pdf`, `*.docx` sueltos en la raíz o fuera de `docs/evidencia_entrega_2/`).
- Hacer `git add <ruta1> <ruta2> ...` **explícitamente** solo con los archivos del cambio actual.
- Si quedan archivos excluidos en el working tree, anotar cuáles son para informarlos al usuario al final.

### 3. Commit Atómico de Cambios Funcionales (Solo Escenario A)

1. Revisar el diff real a commitear con `git diff --staged --stat` (y `git diff --staged` si es necesario verificar que no haya secretos ni código temporal).
2. Crear el commit funcional usando **Conventional Commits**:
   - Formato: `<tipo>(<alcance>): <resumen corto imperativo en español sin punto final>`
   - Tipos permitidos: `feat`, `fix`, `refactor`, `test`, `chore`, `docs`, `perf`, `security`.
   - Alcances habituales: `api`, `ui`, `vlm`, `settlement`, `forensics`, `security`, `db`, `ci`, `infra`.
3. Obtener el hash corto del commit recién creado:
   ```bash
   git rev-parse --short HEAD
   ```
   *(Excepción: solo si el usuario pide explícitamente un único commit combinado, agrupar código y bitácora en el Paso 5).*

### 4. Actualización de `docs/bitacora_cowork_fase2.md` (Plantilla Punto 7)

1. Leer el final de `docs/bitacora_cowork_fase2.md` para identificar el último encabezado `### Iteración #N · ...` y calcular el número siguiente `#(N+1)`.
2. Obtener la fecha actual en formato `YYYY-MM-DD`.
3. **Anexar al final del archivo** en codificación **UTF-8 limpia** (sin modificar ni reescribir entradas anteriores) completando todos los campos obligatorios de la *Plantilla mínima de registro* de `docs/CoWork_2027_Guia.docx`:

```markdown
### Iteración #<N+1> · <Título conciso> (YYYY-MM-DD)

- **Fecha / etapa:** YYYY-MM-DD · <Sub-tarea de PLAN_FASE_2.md o "Post-Fase X · ...">
- **Herramienta y modelo utilizados:** <Herramienta (p. ej. Antigravity + skills/subagentes) y modelo real utilizado en la sesión>
- **Objetivo y contexto:** <Qué problema o necesidad se quería resolver y qué información/restricciones se aportaron a la IA>
- **Prompt o intercambio:** <Prompt representativo y cómo evolucionó (precisiones, restricciones agregadas, salida buscada) o fragmento suficiente del intercambio real>
- **Propuesta de IA:** <Resumen fiel de la alternativa o implementación sugerida por la IA>
- **Decisión humana:** `<Acepté | Modifiqué | Rechacé>` — <Explicación clara del por qué técnico, funcional o de UX>
- **Verificación:** <Fuente, prueba ejecutada (`pytest`, `ruff`, `npm run typecheck`, `npm run build`, `curl`, navegador/Docker), comparación o criterio usado para contrastar la propuesta; solo hechos comprobados>
- **Cambio en el proyecto (antes / después y versión):** <Commit `<short-sha>`, archivos/artefactos modificados, contraste antes vs. después (modelos, contratos, pantallas o arquitectura) y consecuencias sobre otras partes del sistema>
- **Pendiente:** <Dudas, riesgos, limitaciones no verificadas o hipótesis abiertas que deberán validarse más adelante (o indicar explícitamente si no quedan bloqueantes)>
```

4. Si la iteración completó formalmente una sub-tarea de [PLAN_FASE_2.md](../../../docs/PLAN_FASE_2.md) y toda su verificación está verde, marcar `[x]` en la casilla correspondiente del plan. Si es un ajuste post-fase o parcial, no alterar `docs/PLAN_FASE_2.md`.

### 5. Commit Atómico de la Bitácora

Hacer staging explícito únicamente de la bitácora (y `docs/PLAN_FASE_2.md` solo si se actualizó):

```bash
git add docs/bitacora_cowork_fase2.md
git commit -m "docs(cowork): registrar iteracion <N+1> sobre <resumen conciso>"
```

*(Mantener el mensaje de commit en minúsculas, sin acentos obligatorios si se sigue el historial `registrar iteracion <N+1> sobre ...`, y sin punto final).*

### 6. Auditoría "Señal de Co-Work Auténtico" y Reporte

Antes de dar por cerrada la tarea:
1. Verificar en la entrada recién escrita que un lector externo pueda reconstruir de corrido:
   - *(1)* problema y contexto → *(2)* prompt y su evolución → *(3)* propuesta de la IA → *(4)* evaluación y decisión humana → *(5)* cambio antes/después con versión/commit → *(6)* verificación real → *(7)* pendientes/limitaciones.
2. Confirmar estado limpio de los commits ejecutando:
   ```bash
   git status -s
   git log --oneline -n 3
   ```
3. Reportar al usuario de forma concisa:
   - Número y título de la iteración registrada en `docs/bitacora_cowork_fase2.md`.
   - Hashes cortos y mensajes de los commits creados.
   - Lista de archivos excluidos que permanecieron sin commitear en el working tree (si los hubo).
