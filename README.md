# Tablero

Kanban personal para macOS. Un solo archivo Python (`tablero.py`, solo biblioteca estándar) más una interfaz web sin dependencias (`web/`). Corre solo en tu equipo, en `http://127.0.0.1:7777`, y guarda todo en SQLite.

Columnas: Backlog, Por hacer, En curso, En espera, Hecho. Cada tarjeta tiene área, prioridad, vencimiento, notas e historial de cambios.

## Requisitos

- macOS con Python 3.9 o superior (probado con 3.14).
- Google Chrome (opcional; solo para abrir la ventana tipo app).
- Nada que instalar con pip.

## Primer arranque

```bash
git clone <URL-del-repo> ~/Tablero && cd ~/Tablero
python3 tablero.py serve            # interfaz en http://127.0.0.1:7777
```

La carpeta `data/` y la base `data/tablero.db` se crean solas la primera vez. Para usar el comando desde cualquier carpeta:

```bash
mkdir -p ~/.local/bin && ln -s ~/Tablero/tablero.py ~/.local/bin/tablero
tablero --help
```

## Uso diario

- **Captura rápida**: tecla `n`, escribe y Enter. Acepta `#área`, `!alta` y `@viernes` en el mismo título.
- **Mover**: arrastra la tarjeta, o selecciónala y usa las teclas `1` a `5`.
- **Detalle**: clic en la tarjeta para editar, agregar notas, archivar o ver el historial.
- **Seguimiento**: pestaña con indicadores, creadas vs. cerradas por semana, áreas, tarjetas atascadas y vencimientos.

## Línea de comandos

```bash
tablero nueva "Llamar al contador #personal !alta @viernes"
tablero ls
tablero mover 4 en-curso
tablero hecha 4
tablero nota 4 "Quedó de responder el lunes"
tablero resumen
tablero actividad
```

Todos los comandos aceptan `--por <nombre>` para firmar el cambio (queda en el historial) y la mayoría `--json`.

## Configuración (variables de entorno)

| Variable | Por defecto | Para qué |
|---|---|---|
| `TABLERO_PORT` | `7777` | Puerto del servidor |
| `TABLERO_DATA` | `./data` | Carpeta de la base y los respaldos |
| `TABLERO_MD` | vacío (desactivado) | Ruta de un `.md` (por ejemplo, en Obsidian) que se mantiene como espejo de las tarjetas |
| `TABLERO_ACTOR` | `sergio` | Nombre con el que firma el CLI cuando no se pasa `--por` |

## Que arranque solo (opcional)

Copia `com.tablero.plist.example` a `~/Library/LaunchAgents/com.tablero.plist`, reemplaza `RUTA/A/Tablero` por la ruta real y carga:

```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.tablero.plist
launchctl kickstart -k gui/$(id -u)/com.tablero     # reiniciar tras editar tablero.py
launchctl bootout gui/$(id -u)/com.tablero          # detener
```

Para tener un ícono en el escritorio, compila `abrir-tablero.applescript` desde Script Editor (Archivo, Exportar, formato Aplicación).

Más detalle técnico en [HANDOFF.md](HANDOFF.md).
