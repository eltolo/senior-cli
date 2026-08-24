# Plan diferido — Mejoras inspiradas en Antigravity CLI

Fecha: 2026-08-16
Estado: Pendiente; no ejecutar ahora.

## Objetivo
Mejorar seguridad, verificabilidad, control de contexto y mantenibilidad de Senior CLI.

## Backlog priorizado

### P0 — Seguridad y verificación
- [ ] Aplicar filtro de archivos sensibles también en `ContextBuilder.build_for_review()`.
- [ ] Delimitar el contenido de archivos como datos no confiables para reducir prompt injection.
- [ ] Configurar pytest en el entorno y ejecutar la suite.
- [ ] Añadir comandos reproducibles de test, lint y build.
- [ ] Crear `AGENTS.md` con reglas del proyecto.
- [ ] Añadir CI para tests, lint, tipos y build.

### P1 — Contexto y costos
- [ ] Cambiar `_git_diff()` para enviar solo cambios actuales por defecto; hacer el diff histórico opcional.
- [ ] Respetar `context.include_readme`.
- [ ] Hacer atómico el check/registro del límite diario.
- [ ] Revisar permisos/sandbox y limitar escrituras fuera del proyecto.

### P2 — Mantenibilidad y operación
- [ ] Extraer el flujo común repetido de `ask`, `quant`, `review` y `doc`.
- [ ] Centralizar o documentar claramente la ubicación del historial.
- [ ] Eliminar el doble `--json` en la extensión TypeScript.
- [ ] Robustecer `SENIOR_CLI_COMMAND` para ejecutables y módulos Python.

## Flujo de ejecución futuro
1. Explorar y actualizar el contexto.
2. Convertir este backlog en tickets pequeños.
3. Implementar cada cambio con tests primero cuando corresponda.
4. Ejecutar `pytest`, lint y build.
5. Revisar diff y seguridad antes de integrar.

## Fuente
Buenas prácticas de Antigravity CLI:
https://antigravity.google/docs/cli/best-practices/

Revisión del proyecto realizada el 2026-08-16.
