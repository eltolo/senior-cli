# Proceso de trabajo con tickets

Este documento define la política canónica para tareas que requieren seguimiento.

## Capas del esquema

- `tickets.json` / `tickets/`: backlog accionable; qué cambiar, por qué y cómo se verifica.
- `docs/`: detalle operativo; cómo funciona y cómo se usa.
- `~/shared/bita/`: índice cronológico generado; resume eventos, decisiones y links al detalle.
- `AGENTS.md` / `README.md`: reglas de conducta y resumen corto del flujo.
- `git`: implementación y evidencia técnica.
- `Engram`: memoria auxiliar, no canónica.

## Regla central

Un dato vive en una sola capa. Las demás solo lo referencian por ID o link.

## Flujo recomendado

1. Crear o actualizar el ticket antes de tocar código.
2. Implementar el cambio mínimo.
3. Ejecutar tests.
4. Actualizar docs si cambió el uso o la operación.
5. Registrar en `bita` el evento, la decisión y el link al detalle.
6. Cerrar el ticket solo con evidencia verificable.

## Cuándo usar cada cosa

- **Ticket**: si hay trabajo, riesgo, seguimiento o cierre verificable.
- **Bita**: si el cambio merece quedar indexado para consulta rápida.
- **Docs**: si cambió el procedimiento o la explicación necesaria para operar.
- **AGENTS**: si cambió una regla de conducta que deba aplicar a futuro.

## Qué debe tener un buen ticket

- objetivo concreto
- alcance acotado
- criterio de verificación
- dependencias si existen
- notas de riesgo o decisiones de diseño

## Cierre

Un ticket no se cierra por intención: se cierra con tests, evidencia y links al detalle correspondiente.
