# Tablero: nota de traspaso

Preparada el 24-12-2026 por Sergio Saravia para Antonia Bascuñan.

## Resumen

Tablero es un kanban personal que corre local en un Mac: un servidor HTTP de Python (biblioteca estándar), una interfaz web estática y una base SQLite. No hay build, ni dependencias, ni servicios externos. Todo el backend y el CLI viven en `tablero.py` (~1.400 líneas); la interfaz son `web/index.html`, `web/app.css` y `web/app.js`.

Este repositorio trae solo el código. No incluye las tarjetas de Sergio ni sus respaldos: `data/` está excluido en `.gitignore`.

## Arquitectura

```
tablero.py
 ├─ SQLite (data/tablero.db, modo WAL)   tablas: tasks, events, meta
 ├─ Servidor HTTP (127.0.0.1:7777)       API JSON + archivos estáticos de web/
 ├─ CLI (argparse)                       mismos casos de uso, escribe directo en la base
 ├─ Hilo de respaldo diario              data/backups/tablero-AAAA-MM-DD.db, conserva 14
 └─ Hilo del espejo Markdown (opcional)  solo si TABLERO_MD apunta a un archivo
web/   index.html + app.css + app.js (sin framework, sin build)
```

- **Concurrencia**: la interfaz y el CLI escriben a la vez en la misma base gracias a WAL. La interfaz consulta `/api/rev` cada pocos segundos; si el contador `meta.rev` cambió, recarga.
- **Seguridad**: el servidor solo escucha en `127.0.0.1` y rechaza peticiones con `Host` u `Origin` que no sean locales (`_host_ok`, `_origin_ok`). No tiene autenticación; no lo expongas a la red.
- **Historial**: cada cambio de una tarjeta inserta una fila en `events` (actor, tipo, estado anterior y nuevo). De ahí salen la pestaña Seguimiento y la actividad.

## Modelo de datos

`tasks`: `id`, `title`, `notes`, `status` (`backlog|todo|doing|waiting|done`), `priority` (1 alta, 2 media, 3 baja), `area`, `due` (ISO), `position`, `created_by`, `created_at`, `updated_at`, `status_changed_at`, `started_at`, `completed_at`, `archived`.
`events`: `id`, `task_id`, `title`, `at`, `actor`, `kind`, `from_status`, `to_status`, `detail`.
`meta`: `key`, `value` (hoy solo `rev`).

## API

| Método y ruta | Qué hace |
|---|---|
| `GET /api/rev` | Contador de cambios |
| `GET /api/tasks[?archived=1]` | Tarjetas, áreas y hechas de los últimos 7 días |
| `GET /api/stats` | Indicadores de Seguimiento |
| `GET /api/activity?limit=50` | Últimos eventos |
| `POST /api/tasks` | Crear (`text` con `#área !prio @fecha`, o `title` + campos) |
| `GET/PATCH/DELETE /api/tasks/<id>` | Leer con historial, editar, eliminar |
| `POST /api/tasks/<id>/comments` | Agregar nota |
| `POST /api/tasks/<id>/archive` | Archivar o restaurar |
| `POST /api/archive-done` | Archivar todas las hechas |

## Cosas que debes saber

1. **Valores por defecto de Sergio.** El actor por defecto es `sergio` (`created_by` y `TABLERO_ACTOR`), y los textos de la interfaz mencionan a Sergio y a Hermes (su asistente de IA; ver abajo). Si vas a usarlo tú, cambia `TABLERO_ACTOR` y revisa `actorName` en `web/app.js` (línea ~114) y las líneas ~235, ~300 y ~685.
2. **Espejo en Obsidian: desactivado en esta copia.** En la versión de Sergio apuntaba a su vault. Para activarlo: `TABLERO_MD=/ruta/pendientes.md`. El Tablero regenera ese archivo y reimporta cambios cuando lleva 20 segundos quieto (`MD_STABLE_SECONDS`).
3. **Hermes.** Es un agente de IA propio de Sergio que usa el CLI con `--por hermes`. No es parte del traspaso; el código solo lo trata como un actor más. Puedes ignorarlo o reemplazarlo por tu propio agente con otro `--por`.
4. **launchd.** La versión de Sergio usa la etiqueta `com.sergio.tablero`; aquí queda como `com.tablero` en `com.tablero.plist.example`.
5. **Respaldos.** Diarios y automáticos mientras el servidor está corriendo (14 días). Restaurar es copiar un `tablero-AAAA-MM-DD.db` sobre `data/tablero.db` con el servidor detenido.
6. **Sin pruebas automatizadas.** Hoy no hay suite de tests. Es el primer hueco a cubrir si vas a modificar la lógica de parseo de títulos (`#`, `!`, `@`) o la sincronización con Markdown.

## Verificación rápida

```bash
TABLERO_DATA=/tmp/tablero-prueba TABLERO_PORT=7790 python3 tablero.py serve &
curl -s http://127.0.0.1:7790/api/rev
TABLERO_DATA=/tmp/tablero-prueba tablero nueva "Prueba #demo !alta @viernes"
TABLERO_DATA=/tmp/tablero-prueba tablero ls
```

## Contacto

Dudas sobre el diseño o las decisiones: Sergio Saravia.
