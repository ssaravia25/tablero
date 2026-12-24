#!/opt/homebrew/bin/python3
# -*- coding: utf-8 -*-
"""
Tablero: kanban personal de Sergio, compartido con Hermes.

Un solo archivo, solo biblioteca estándar. La base vive en data/tablero.db
(SQLite en modo WAL), así que la interfaz web y la línea de comandos pueden
escribir al mismo tiempo sin pisarse.

Ejemplos:
  tablero nueva "Revisar contrato proveedor #kobo !alta @viernes"
  tablero ls
  tablero mover 12 en-curso
  tablero hecha 12
  tablero nota 12 "Llamé, quedan de responder el lunes"
  tablero resumen
  tablero serve          # interfaz en http://127.0.0.1:7777
"""
from __future__ import annotations

import argparse
import calendar
import datetime as dt
import json
import os
import re
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
import traceback
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("TABLERO_DATA", ROOT / "data"))
DB_PATH = DATA / "tablero.db"
WEB = ROOT / "web"
HOST = "127.0.0.1"
PORT = int(os.environ.get("TABLERO_PORT", "7777"))
URL = f"http://{HOST}:{PORT}/"
BACKUPS_KEEP = 14

STATUSES = ["backlog", "todo", "doing", "waiting", "done"]
STATUS_LABEL = {
    "backlog": "Backlog",
    "todo": "Por hacer",
    "doing": "En curso",
    "waiting": "En espera",
    "done": "Hecho",
}
STATUS_ALIASES = {
    "backlog": "backlog", "ideas": "backlog", "idea": "backlog", "algun-dia": "backlog", "someday": "backlog",
    "todo": "todo", "por-hacer": "todo", "porhacer": "todo", "hacer": "todo", "pendiente": "todo", "pendientes": "todo",
    "doing": "doing", "en-curso": "doing", "encurso": "doing", "curso": "doing", "haciendo": "doing",
    "en-progreso": "doing", "progreso": "doing", "wip": "doing", "in-progress": "doing",
    "waiting": "waiting", "en-espera": "waiting", "espera": "waiting", "esperando": "waiting",
    "bloqueado": "waiting", "bloqueada": "waiting", "blocked": "waiting",
    "done": "done", "hecho": "done", "hecha": "done", "listo": "done", "lista": "done",
    "terminado": "done", "terminada": "done", "cerrado": "done", "cerrada": "done", "completado": "done",
}
PRIO_LABEL = {1: "Alta", 2: "Media", 3: "Baja"}
PRIO_ALIASES = {
    "alta": 1, "high": 1, "urgente": 1, "1": 1,
    "media": 2, "normal": 2, "medium": 2, "2": 2,
    "baja": 3, "low": 3, "3": 3,
}
MONTHS = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
    "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
}

# Espejo en Obsidian: el Tablero manda y regenera este archivo; acepta casillas y líneas nuevas.
_md_env = os.environ.get("TABLERO_MD", "")
MD_PATH = Path(_md_env) if _md_env else None
MD_STABLE_SECONDS = 20          # espera a que termines de escribir en Obsidian antes de importar
DONE_WINDOW_DAYS = 14
NO_AREA = "Sin área"
STATUS_TAG = {"doing": "en-curso", "waiting": "en-espera", "backlog": "backlog"}
TAG_STATUS = {v: k for k, v in STATUS_TAG.items()}
PRIO_TAG = {1: "alta", 3: "baja"}
TAG_PRIO = {v: k for k, v in PRIO_TAG.items()}
MD_LINE = re.compile(r"^\s*[-*+]\s+\[(.)\]\s+(.*?)\s*$")
MD_HEAD = re.compile(r"^#{2,6}\s+(.+?)\s*#*\s*$")

WEEKDAYS = {
    "lunes": 0, "lun": 0, "martes": 1, "mar": 1, "miercoles": 2, "mie": 2,
    "jueves": 3, "jue": 3, "viernes": 4, "vie": 4, "sabado": 5, "sab": 5, "domingo": 6, "dom": 6,
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    title             TEXT    NOT NULL,
    notes             TEXT    NOT NULL DEFAULT '',
    status            TEXT    NOT NULL DEFAULT 'todo',
    priority          INTEGER NOT NULL DEFAULT 2,
    area              TEXT    NOT NULL DEFAULT '',
    due               TEXT,
    position          REAL    NOT NULL DEFAULT 0,
    created_by        TEXT    NOT NULL DEFAULT 'sergio',
    created_at        TEXT    NOT NULL,
    updated_at        TEXT    NOT NULL,
    status_changed_at TEXT    NOT NULL,
    started_at        TEXT,
    completed_at      TEXT,
    archived          INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id     INTEGER NOT NULL,
    title       TEXT    NOT NULL DEFAULT '',
    at          TEXT    NOT NULL,
    actor       TEXT    NOT NULL,
    kind        TEXT    NOT NULL,
    from_status TEXT,
    to_status   TEXT,
    detail      TEXT    NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status, archived, position);
CREATE INDEX IF NOT EXISTS idx_events_task ON events(task_id, id);
INSERT OR IGNORE INTO meta(key, value) VALUES ('rev', '0');
"""


class NotFound(Exception):
    pass


# --------------------------------------------------------------------------
# Utilidades de texto y fechas
# --------------------------------------------------------------------------

def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def _key(s) -> str:
    s = _strip_accents(str(s)).lower().strip()
    return re.sub(r"[\s_]+", "-", s)


def now_iso() -> str:
    return dt.datetime.now().replace(microsecond=0).isoformat()


def parse_iso(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s)


def fmt_date(iso: str | None) -> str:
    if not iso:
        return ""
    y, m, d = iso[:10].split("-")
    return f"{d}-{m}-{y}"


def fmt_dt(iso: str | None) -> str:
    if not iso:
        return ""
    return f"{fmt_date(iso)} {iso[11:16]}"


def fmt_num(x: float, dec: int = 1) -> str:
    return f"{x:.{dec}f}".replace(".", ",")


def parse_status(v) -> str:
    k = _key(v)
    if k in STATUS_ALIASES:
        return STATUS_ALIASES[k]
    raise ValueError(f"Estado desconocido «{v}». Usa: backlog, por-hacer, en-curso, en-espera o hecho.")


def parse_prio(v) -> int:
    if isinstance(v, int) and v in PRIO_LABEL:
        return v
    k = _key(v)
    if k in PRIO_ALIASES:
        return PRIO_ALIASES[k]
    raise ValueError(f"Prioridad desconocida «{v}». Usa alta, media o baja.")


def parse_due(v, today: dt.date | None = None) -> str | None:
    """Convierte expresiones como 'viernes', '+3', '25-12', 'fin de mes' a AAAA-MM-DD."""
    if v is None:
        return None
    raw = str(v).strip()
    s = _key(raw)
    if s in ("", "none", "null", "sin", "sin-fecha", "ninguna", "no", "-", "quitar"):
        return None
    t = today or dt.date.today()

    def out(d: dt.date) -> str:
        return d.isoformat()

    if s == "hoy":
        return out(t)
    if s == "manana":
        return out(t + dt.timedelta(days=1))
    if s == "pasado-manana":
        return out(t + dt.timedelta(days=2))
    if s in ("fin-de-mes", "fin-mes"):
        return out(t.replace(day=calendar.monthrange(t.year, t.month)[1]))
    if s in ("proxima-semana", "semana-proxima", "prox-semana"):
        return out(t + dt.timedelta(days=7 - t.weekday()))
    if s in ("fin-de-semana", "finde"):
        delta = (5 - t.weekday()) % 7
        return out(t + dt.timedelta(days=delta))
    m = re.fullmatch(r"\+(\d{1,3})(d|dia|dias)?", s)
    if m:
        return out(t + dt.timedelta(days=int(m.group(1))))
    m = re.fullmatch(r"\+(\d{1,2})(s|sem|semana|semanas)", s)
    if m:
        return out(t + dt.timedelta(weeks=int(m.group(1))))
    wd = re.sub(r"^(el|este|esta|proximo|proxima|prox)-", "", s)
    if wd in WEEKDAYS:
        delta = (WEEKDAYS[wd] - t.weekday()) % 7 or 7
        return out(t + dt.timedelta(days=delta))
    try:
        m = re.fullmatch(r"(?:el-)?(\d{1,2})-(?:de-)?([a-z]+)(?:-(?:de-|del-)?(\d{4}))?", s)
        if m and m.group(2) in MONTHS:
            if m.group(3):
                return out(dt.date(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1))))
            d = dt.date(t.year, MONTHS[m.group(2)], int(m.group(1)))
            if (t - d).days > 60:
                d = d.replace(year=t.year + 1)
            return out(d)
        m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(t.*)?", s)
        if m:
            return out(dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
        m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})", s)
        if m:
            y = int(m.group(3))
            y = y + 2000 if y < 100 else y
            return out(dt.date(y, int(m.group(2)), int(m.group(1))))
        m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})", s)
        if m:
            d = dt.date(t.year, int(m.group(2)), int(m.group(1)))
            if (t - d).days > 60:
                d = d.replace(year=t.year + 1)
            return out(d)
    except ValueError:
        raise ValueError(f"La fecha «{raw}» no existe.")
    raise ValueError(
        f"No entiendo la fecha «{raw}». Usa DD-MM-AAAA, DD-MM, hoy, mañana, un día de la semana, +3 o fin de mes."
    )


def due_phrase(iso: str | None, today: dt.date | None = None) -> str:
    if not iso:
        return ""
    t = today or dt.date.today()
    n = (dt.date.fromisoformat(iso) - t).days
    if n < -1:
        return f"vencida hace {-n} d"
    if n == -1:
        return "venció ayer"
    if n == 0:
        return "vence hoy"
    if n == 1:
        return "vence mañana"
    if n <= 14:
        return f"vence en {n} d"
    return f"vence el {fmt_date(iso)}"


def parse_quick(text: str) -> dict:
    """Extrae #área, !prioridad y @fecha de un título escrito de corrido."""
    area = prio = due = None
    words = []
    for tok in text.split():
        m = re.fullmatch(r"#([^\W\d_][\w\-]*)", tok)
        if m and area is None:
            area = re.sub(r"[-_]+", " ", m.group(1))
            continue
        if tok.startswith("!") and len(tok) > 1 and prio is None and _key(tok[1:]) in PRIO_ALIASES:
            prio = PRIO_ALIASES[_key(tok[1:])]
            continue
        if tok.startswith("@") and len(tok) > 1 and due is None:
            try:
                due = parse_due(tok[1:])
                continue
            except ValueError:
                pass
        words.append(tok)
    return {"title": " ".join(words).strip(), "area": area, "priority": prio, "due": due}


def actor_label(a: str) -> str:
    return {"sergio": "Sergio", "hermes": "Hermes"}.get(a, (a or "?").capitalize())


# --------------------------------------------------------------------------
# Base de datos
# --------------------------------------------------------------------------

def connect() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=15000")
    conn.executescript(SCHEMA)
    return conn


class Tx:
    """Transacción de escritura (BEGIN IMMEDIATE evita choques entre procesos)."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        self.conn.execute("BEGIN IMMEDIATE")
        return self.conn

    def __exit__(self, et, e, tb):
        self.conn.execute("COMMIT" if et is None else "ROLLBACK")
        return False


def _bump(conn):
    conn.execute("UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'rev'")


def get_rev(conn) -> int:
    return int(conn.execute("SELECT value FROM meta WHERE key='rev'").fetchone()[0])


def _log(conn, task_id, title, actor, kind, from_status=None, to_status=None, detail=""):
    conn.execute(
        "INSERT INTO events(task_id, title, at, actor, kind, from_status, to_status, detail) VALUES (?,?,?,?,?,?,?,?)",
        (task_id, title, now_iso(), actor, kind, from_status, to_status, detail),
    )
    _bump(conn)


TASK_SELECT = """
SELECT t.*,
  (SELECT COUNT(*) FROM events e WHERE e.task_id = t.id AND e.kind = 'comment') AS n_comments,
  (SELECT e.actor FROM events e WHERE e.task_id = t.id ORDER BY e.id DESC LIMIT 1) AS last_actor,
  (SELECT e.at FROM events e WHERE e.task_id = t.id ORDER BY e.id DESC LIMIT 1) AS last_event_at
FROM tasks t
"""


def _task(row) -> dict:
    d = dict(row)
    d["status_label"] = STATUS_LABEL.get(d["status"], d["status"])
    d["priority_label"] = PRIO_LABEL.get(d["priority"], "")
    return d


def _row(conn, tid) -> sqlite3.Row:
    r = conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
    if r is None:
        raise NotFound(f"No existe la tarjeta #{tid}.")
    return r


KNOWN_AREAS = ["Kobo", "Trading", "Inversión", "Investigación", "Clases", "Clientes",
               "Finanzas personales", "Infraestructura AI", "Personal"]


def normalize_area(conn, area) -> str:
    """Escribe siempre igual un área: primero las conocidas, luego las ya usadas."""
    a = re.sub(r"[\s_-]+", " ", str(area or "").strip().lstrip("#").strip())[:40]
    if not a:
        return ""
    for known in KNOWN_AREAS:
        if _key(known) == _key(a):
            return known
    for r in conn.execute("SELECT DISTINCT area FROM tasks WHERE area <> ''"):
        if _key(r["area"]) == _key(a):
            return r["area"]
    return a[0].upper() + a[1:]


def _end_position(conn, status) -> float:
    r = conn.execute("SELECT MAX(position) FROM tasks WHERE status = ? AND archived = 0", (status,)).fetchone()
    return (r[0] or 0) + 1


def _renumber(conn, status):
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM tasks WHERE status = ? AND archived = 0 ORDER BY position, id", (status,))]
    for i, tid in enumerate(ids, start=1):
        conn.execute("UPDATE tasks SET position = ? WHERE id = ?", (float(i), tid))


def create_task(conn, title, actor="sergio", status="todo", priority=None, area=None, due=None,
                notes="", quick=True) -> dict:
    title = " ".join(str(title or "").split())
    if quick:
        q = parse_quick(title)
        title = q["title"]
        area = area if area not in (None, "") else q["area"]
        priority = priority if priority not in (None, "") else q["priority"]
        due = due if due not in (None, "") else q["due"]
    if not title:
        raise ValueError("La tarjeta necesita un título.")
    if len(title) > 300:
        raise ValueError("El título es demasiado largo (máximo 300 caracteres).")
    status = parse_status(status or "todo")
    prio = parse_prio(priority) if priority not in (None, "") else 2
    due = parse_due(due) if due not in (None, "") else None
    ts = now_iso()
    with Tx(conn):
        area = normalize_area(conn, area)
        cur = conn.execute(
            """INSERT INTO tasks(title, notes, status, priority, area, due, position, created_by,
                                 created_at, updated_at, status_changed_at, started_at, completed_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (title, str(notes or "").strip(), status, prio, area, due, _end_position(conn, status), actor,
             ts, ts, ts, ts if status == "doing" else None, ts if status == "done" else None),
        )
        tid = cur.lastrowid
        _log(conn, tid, title, actor, "created", None, status)
    return get_task(conn, tid)


EDIT_LABEL = {"title": "título", "notes": "notas", "priority": "prioridad", "area": "área", "due": "vencimiento"}


def update_task(conn, tid, actor="sergio", **f) -> dict:
    with Tx(conn):
        t = _row(conn, tid)
        sets, edited = {}, []
        if f.get("title") is not None:
            v = " ".join(str(f["title"]).split())
            if not v:
                raise ValueError("El título no puede quedar vacío.")
            if v != t["title"]:
                sets["title"] = v[:300]
                edited.append("title")
        if f.get("notes") is not None:
            v = str(f["notes"]).strip()
            if v != t["notes"]:
                sets["notes"] = v
                edited.append("notes")
        if f.get("priority") not in (None, ""):
            v = parse_prio(f["priority"])
            if v != t["priority"]:
                sets["priority"] = v
                edited.append("priority")
        if "area" in f and f["area"] is not None:
            v = normalize_area(conn, f["area"])
            if v != t["area"]:
                sets["area"] = v
                edited.append("area")
        if "due" in f:
            v = parse_due(f["due"]) if f["due"] not in (None, "") else None
            if v != t["due"]:
                sets["due"] = v
                edited.append("due")
        new_status = parse_status(f["status"]) if f.get("status") not in (None, "") else t["status"]
        moved = new_status != t["status"]
        ts = now_iso()
        if moved:
            sets["status"] = new_status
            sets["status_changed_at"] = ts
            if new_status == "doing" and not t["started_at"]:
                sets["started_at"] = ts
            if new_status == "done":
                sets["completed_at"] = ts
            elif t["status"] == "done":
                sets["completed_at"] = None
        reposition = f.get("position") not in (None, "")
        if reposition:
            sets["position"] = float(f["position"])
        elif moved:
            sets["position"] = _end_position(conn, new_status)
        if not sets:
            return get_task(conn, tid)
        sets["updated_at"] = ts
        conn.execute(
            f"UPDATE tasks SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?",
            (*sets.values(), tid),
        )
        title = sets.get("title", t["title"])
        if moved:
            _log(conn, tid, title, actor, "moved", t["status"], new_status)
        if edited:
            parts = []
            for k in edited:
                if k == "due":
                    parts.append(f"vencimiento {fmt_date(sets['due']) or 'sin fecha'}")
                elif k == "priority":
                    parts.append(f"prioridad {PRIO_LABEL[sets['priority']].lower()}")
                elif k == "area":
                    parts.append(f"área {sets['area'] or 'sin área'}")
                else:
                    parts.append(EDIT_LABEL[k])
            _log(conn, tid, title, actor, "edited", detail=", ".join(parts))
        if reposition or moved:
            _renumber(conn, new_status)
            if not moved and not edited:
                _bump(conn)
    return get_task(conn, tid)


def add_comment(conn, tid, text, actor="sergio") -> dict:
    text = str(text or "").strip()
    if not text:
        raise ValueError("La nota está vacía.")
    with Tx(conn):
        t = _row(conn, tid)
        conn.execute("UPDATE tasks SET updated_at = ? WHERE id = ?", (now_iso(), tid))
        _log(conn, tid, t["title"], actor, "comment", detail=text[:4000])
    return get_task(conn, tid)


def set_archived(conn, tid, archived=True, actor="sergio") -> dict:
    with Tx(conn):
        t = _row(conn, tid)
        if bool(t["archived"]) == bool(archived):
            return get_task(conn, tid)
        pos = _end_position(conn, t["status"]) if not archived else t["position"]
        conn.execute("UPDATE tasks SET archived = ?, updated_at = ?, position = ? WHERE id = ?",
                     (1 if archived else 0, now_iso(), pos, tid))
        _log(conn, tid, t["title"], actor, "archived" if archived else "restored")
    return get_task(conn, tid)


def archive_done(conn, actor="sergio") -> int:
    with Tx(conn):
        rows = conn.execute("SELECT id, title FROM tasks WHERE status = 'done' AND archived = 0").fetchall()
        for r in rows:
            conn.execute("UPDATE tasks SET archived = 1, updated_at = ? WHERE id = ?", (now_iso(), r["id"]))
            _log(conn, r["id"], r["title"], actor, "archived")
    return len(rows)


def delete_task(conn, tid, actor="sergio") -> dict:
    with Tx(conn):
        t = _row(conn, tid)
        conn.execute("DELETE FROM tasks WHERE id = ?", (tid,))
        _log(conn, tid, t["title"], actor, "deleted", t["status"], None)
    return dict(t)


def get_task(conn, tid, with_events=False) -> dict:
    r = conn.execute(TASK_SELECT + " WHERE t.id = ?", (tid,)).fetchone()
    if r is None:
        raise NotFound(f"No existe la tarjeta #{tid}.")
    d = _task(r)
    if with_events:
        d["events"] = [dict(e) for e in conn.execute(
            "SELECT * FROM events WHERE task_id = ? ORDER BY id DESC", (tid,))]
    return d


def list_tasks(conn, status=None, area=None, archived=False, q=None) -> list[dict]:
    sql, args = TASK_SELECT + " WHERE t.archived = ?", [1 if archived else 0]
    if status:
        sql += " AND t.status = ?"
        args.append(parse_status(status))
    if area:
        sql += " AND lower(t.area) = lower(?)"
        args.append(normalize_area(conn, area))
    rows = [_task(r) for r in conn.execute(sql, args)]
    if q:
        k = _key(q)
        rows = [r for r in rows if k in _key(f"{r['title']} {r['notes']} {r['area']}")]
    order = {s: i for i, s in enumerate(STATUSES)}
    rows.sort(key=lambda r: (order.get(r["status"], 9), r["position"], r["id"]))
    return rows


def done_since(conn, days=7) -> int:
    """Cerradas en los últimos N días, incluidas las ya archivadas."""
    since = (dt.datetime.now() - dt.timedelta(days=days)).isoformat()
    return conn.execute("SELECT COUNT(*) FROM tasks WHERE status = 'done' AND completed_at >= ?", (since,)).fetchone()[0]


def list_areas(conn) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT area FROM tasks WHERE area <> '' AND archived = 0 GROUP BY area ORDER BY COUNT(*) DESC, area")]


def activity(conn, limit=30, actor=None) -> list[dict]:
    sql, args = "SELECT * FROM events", []
    if actor:
        sql += " WHERE actor = ?"
        args.append(actor)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    return [dict(r) for r in conn.execute(sql, args)]


def stats(conn) -> dict:
    today = dt.date.today()
    now = dt.datetime.now()
    t_iso = today.isoformat()
    live = [_task(r) for r in conn.execute(TASK_SELECT + " WHERE t.archived = 0")]
    every = [dict(r) for r in conn.execute("SELECT * FROM tasks")]
    open_ = [r for r in live if r["status"] != "done"]
    week_later = (today + dt.timedelta(days=7)).isoformat()
    overdue = sorted((r for r in open_ if r["due"] and r["due"] < t_iso), key=lambda r: r["due"])
    soon = sorted((r for r in open_ if r["due"] and t_iso <= r["due"] <= week_later), key=lambda r: r["due"])
    since7 = (now - dt.timedelta(days=7)).isoformat()
    since30 = (now - dt.timedelta(days=30)).isoformat()
    done7 = done_since(conn, 7)
    created7 = sum(1 for r in every if r["created_at"] >= since7)

    cycles = []
    for r in every:
        if r["status"] == "done" and (r["completed_at"] or "") >= since30:
            start = r["started_at"] or r["created_at"]
            cycles.append(max(0.0, (parse_iso(r["completed_at"]) - parse_iso(start)).total_seconds() / 86400))
    cycle_median = round(statistics.median(cycles), 1) if cycles else None

    monday = today - dt.timedelta(days=today.weekday())
    weeks = []
    for i in range(7, -1, -1):
        ws = monday - dt.timedelta(weeks=i)
        we = ws + dt.timedelta(days=7)
        a, b = ws.isoformat(), we.isoformat()
        weeks.append({
            "start": a,
            "end": (we - dt.timedelta(days=1)).isoformat(),
            "created": sum(1 for r in every if a <= r["created_at"][:10] < b),
            "done": sum(1 for r in every if r["status"] == "done" and a <= (r["completed_at"] or "")[:10] < b),
        })

    by_area: dict[str, int] = {}
    for r in open_:
        by_area[r["area"] or "Sin área"] = by_area.get(r["area"] or "Sin área", 0) + 1
    areas = sorted(({"area": k, "open": v} for k, v in by_area.items()), key=lambda x: (-x["open"], x["area"]))

    aging = []
    for r in open_:
        if r["status"] in ("doing", "waiting"):
            days = (now - parse_iso(r["status_changed_at"])).total_seconds() / 86400
            aging.append({**r, "days_in_status": round(days, 1)})
    aging.sort(key=lambda r: -r["days_in_status"])

    horizon = (today + dt.timedelta(days=14)).isoformat()
    upcoming = sorted((r for r in open_ if r["due"] and r["due"] <= horizon), key=lambda r: (r["due"], r["priority"]))

    actors7 = {r["actor"]: r["n"] for r in conn.execute(
        "SELECT actor, COUNT(*) AS n FROM events WHERE at >= ? GROUP BY actor", (since7,))}

    return {
        "today": t_iso,
        "rev": get_rev(conn),
        "counts": {s: sum(1 for r in live if r["status"] == s) for s in STATUSES},
        "open": len(open_),
        "overdue": overdue,
        "due_soon": soon,
        "done_7d": done7,
        "created_7d": created7,
        "cycle_median_days": cycle_median,
        "cycle_sample": len(cycles),
        "weeks": weeks,
        "areas": areas,
        "aging": aging,
        "upcoming": upcoming,
        "actors_7d": actors7,
        "activity": activity(conn, 40),
    }


# --------------------------------------------------------------------------
# Respaldo diario
# --------------------------------------------------------------------------

def backup_once():
    folder = DATA / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"tablero-{dt.date.today().isoformat()}.db"
    if dest.exists():
        return
    src = connect()
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    old = sorted(folder.glob("tablero-*.db"))[:-BACKUPS_KEEP]
    for p in old:
        p.unlink(missing_ok=True)


def _backup_loop():
    while True:
        try:
            backup_once()
        except Exception:
            traceback.print_exc()
        time.sleep(3600)


# --------------------------------------------------------------------------
# Espejo en Obsidian (pendientes.md)
# --------------------------------------------------------------------------
#
# El Tablero es la fuente de verdad. Cada vez que algo cambia, reescribe
# pendientes.md agrupado por área. Si el archivo se edita desde fuera
# (Obsidian, Hermes), espera a que quede quieto MD_STABLE_SECONDS y aplica
# solo lo que cambió respecto de la última versión que escribió:
#   - línea nueva "- [ ] texto" bajo una sección  -> tarjeta nueva en esa área
#   - casilla marcada o desmarcada               -> hecha / reabierta
#   - #en-curso, #en-espera, #backlog, #alta, #baja, "— vence DD-MM-AAAA", título y sección
# Borrar una línea no borra la tarjeta (vuelve a aparecer): eso se hace en el Tablero.

def get_meta(conn, key, default=None):
    r = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return r[0] if r else default


def set_meta(conn, key, value):
    conn.execute("INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (key, value))


def md_line(r) -> str:
    done = r["status"] == "done"
    bits = [r["title"]]
    if r["due"] and not done:
        bits.append(f"— vence {fmt_date(r['due'])}")
    if not done and r["status"] in STATUS_TAG:
        bits.append("#" + STATUS_TAG[r["status"]])
    if r["priority"] in PRIO_TAG:
        bits.append("#" + PRIO_TAG[r["priority"]])
    return f"- [{'x' if done else ' '}] {' '.join(bits)} ^t{r['id']}"


def render_md(conn) -> str:
    limit = (dt.datetime.now() - dt.timedelta(days=DONE_WINDOW_DAYS)).isoformat()
    rows = [dict(r) for r in conn.execute("SELECT * FROM tasks WHERE archived = 0 ORDER BY id")]
    rows = [r for r in rows if r["status"] != "done" or (r["completed_at"] or "") >= limit]
    first: dict[str, int] = {}
    for r in rows:
        first.setdefault(r["area"], r["id"])
    areas = sorted(first, key=lambda a: (a == "", first[a]))
    rank = {"doing": 0, "todo": 1, "waiting": 2, "backlog": 3, "done": 4}
    out = [
        "# Pendientes",
        "",
        "> Espejo automático del Tablero (http://127.0.0.1:7777). Aquí puedes marcar casillas y agregar "
        "líneas `- [ ] tarea` bajo cualquier sección; se importan solas. Para mover, archivar o borrar, "
        f"usa el Tablero o pídeselo a Hermes. Las hechas se muestran {DONE_WINDOW_DAYS} días.",
        f"> Actualizado el {fmt_dt(now_iso())}",
        "",
    ]
    for a in areas:
        out.append(f"## {a or NO_AREA}")
        group = sorted((r for r in rows if r["area"] == a), key=lambda r: (rank.get(r["status"], 9), r["position"], r["id"]))
        out.extend(md_line(r) for r in group)
        out.append("")
    if not rows:
        out += [f"## {NO_AREA}", ""]
    return "\n".join(out).rstrip() + "\n"


def parse_md(text) -> list[dict]:
    items, area = [], ""
    for line in (text or "").splitlines():
        hm = MD_HEAD.match(line)
        if hm:
            area = hm.group(1).strip()
            if _key(area) == _key(NO_AREA):
                area = ""
            continue
        m = MD_LINE.match(line)
        if not m:
            continue
        mark, body = m.group(1), m.group(2)
        tid = None
        im = re.search(r"\s*\^t(\d+)\s*$", body)
        if im:
            tid = int(im.group(1))
            body = body[:im.start()]
        found = {"status": None, "prio": None}

        def tag(mt):
            k = _key(mt.group(1))
            if k in TAG_STATUS:
                found["status"] = TAG_STATUS[k]
                return ""
            if k in TAG_PRIO:
                found["prio"] = TAG_PRIO[k]
                return ""
            return mt.group(0)

        body = re.sub(r"(?<!\S)#([^\s#]+)", tag, body)
        due = None
        for pat in (r"\s*[—–-]+\s*vence\s+(\S+)", r"\s*📅\s*(\S+)"):
            dm = re.search(pat, body, re.I)
            if dm:
                try:
                    due = parse_due(dm.group(1))
                    body = body[:dm.start()] + body[dm.end():]
                    break
                except ValueError:
                    pass
        if due is None:
            pm = re.match(r"^\*\*(.+?)\*\*\s*[—–:-]+\s*", body)
            if pm:
                try:
                    due = parse_due(pm.group(1))
                    body = body[pm.end():]
                except ValueError:
                    pass
        status = found["status"] or ("doing" if mark == "/" else None)
        items.append({"id": tid, "area": area, "checked": mark in "xX", "status": status,
                      "prio": found["prio"], "due": due, "title": " ".join(body.split())})
    return items


def import_md(conn, text, base_text="", actor="obsidian") -> dict:
    base = {p["id"]: p for p in parse_md(base_text) if p["id"]}
    res = {"creadas": 0, "actualizadas": 0}
    for p in parse_md(text):
        if p["id"] is None:
            if p["title"]:
                status = "done" if p["checked"] else (p["status"] or "todo")
                create_task(conn, p["title"], actor, status=status, priority=p["prio"], area=p["area"],
                            due=p["due"], quick=False)
                res["creadas"] += 1
            continue
        try:
            t = _row(conn, p["id"])
        except NotFound:
            continue
        if t["archived"]:
            continue
        b = base.get(p["id"])

        def changed(k):
            return b is None or b[k] != p[k]

        f = {}
        if changed("checked"):
            if p["checked"] and t["status"] != "done":
                f["status"] = "done"
            elif not p["checked"] and t["status"] == "done":
                f["status"] = p["status"] or "todo"
        if "status" not in f and not p["checked"] and p["status"] and changed("status") and p["status"] != t["status"]:
            f["status"] = p["status"]
        if b is not None:  # ediciones de texto: solo contra la última versión que escribió el Tablero
            if changed("title") and p["title"] and p["title"] != t["title"]:
                f["title"] = p["title"]
            if changed("due") and p["due"] != t["due"]:
                f["due"] = p["due"] or ""
            if changed("prio") and (p["prio"] or 2) != t["priority"]:
                f["priority"] = p["prio"] or 2
            if changed("area") and normalize_area(conn, p["area"]) != t["area"]:
                f["area"] = p["area"]
        if f:
            update_task(conn, p["id"], actor, **f)
            res["actualizadas"] += 1
    return res


def write_md(conn):
    rev = get_rev(conn)
    text = render_md(conn)
    tmp = MD_PATH.parent / f".{MD_PATH.name}.tablero-tmp"
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, MD_PATH)
    set_meta(conn, "md_base", text)
    set_meta(conn, "md_rev", str(rev))


_md_state = {"pending": None, "since": 0.0}


def md_sync(conn, force=False) -> str | None:
    """Un paso de sincronización. Devuelve qué hizo, o None si no había nada."""
    if MD_PATH is None:
        return None
    if not MD_PATH.parent.is_dir():
        raise FileNotFoundError(f"No existe la carpeta {MD_PATH.parent}")
    base = get_meta(conn, "md_base")
    try:
        current = MD_PATH.read_text(encoding="utf-8")
    except FileNotFoundError:
        current = None
    if current is not None and current != base:
        key = hash(current)
        if not force:
            if _md_state["pending"] != key:
                _md_state.update(pending=key, since=time.time())
                return None
            if time.time() - _md_state["since"] < MD_STABLE_SECONDS:
                return None
        if base is None:  # primera sincronización: guarda el archivo tal como estaba
            folder = DATA / "backups"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"pendientes-antes-del-tablero-{dt.datetime.now():%Y%m%d-%H%M%S}.md").write_text(current, encoding="utf-8")
        res = import_md(conn, current, base or "")
        _md_state["pending"] = None
        write_md(conn)
        return f"importado de {MD_PATH.name}: {res['creadas']} nuevas, {res['actualizadas']} actualizadas"
    if current is None or get_meta(conn, "md_rev") != str(get_rev(conn)):
        write_md(conn)
        return f"escrito {MD_PATH.name}"
    return None


def _md_loop():
    last_error = None
    while True:
        conn = None
        try:
            conn = connect()
            msg = md_sync(conn)
            if msg and msg.startswith("importado"):
                print(f"[{now_iso()}] {msg}", flush=True)
            last_error = None
        except Exception as e:  # sin permiso, carpeta movida, etc.: avisa una vez y reintenta
            if str(e) != last_error:
                print(f"[{now_iso()}] Espejo {MD_PATH}: {e}", flush=True)
                last_error = str(e)
            time.sleep(30)
        finally:
            if conn is not None:
                conn.close()
        time.sleep(1)


# --------------------------------------------------------------------------
# Servidor web
# --------------------------------------------------------------------------

STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
}
TASK_RE = re.compile(r"^/api/tasks/(\d+)(?:/(comments|archive))?$")


class Handler(BaseHTTPRequestHandler):
    server_version = "Tablero/1.0"
    actor = "sergio"

    def log_message(self, fmt, *args):
        # Registra solo aperturas de la ventana y cambios; el sondeo cada 2,5 s no.
        if self.command in ("POST", "PATCH", "DELETE") or self.path == "/":
            print(f"[{now_iso()}] {self.command} {self.path} {args[1] if len(args) > 1 else ''}", flush=True)

    # -- seguridad: solo localhost y mismo origen ---------------------------
    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").lower()
        return host in {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        return origin is None or origin.lower() in {f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"}

    def _send(self, code, payload, ctype="application/json; charset=utf-8"):
        body = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1_000_000:
            raise ValueError("Solicitud demasiado grande.")
        if n == 0:
            return {}
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise ValueError("Se esperaba JSON.")
        data = json.loads(self.rfile.read(n).decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Se esperaba un objeto JSON.")
        return data

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PATCH(self):
        self._dispatch("PATCH")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _dispatch(self, method):
        if not self._host_ok() or not self._origin_ok():
            return self._send(403, {"error": "Acceso solo desde este equipo."})
        url = urlparse(self.path)
        path = url.path
        qs = parse_qs(url.query)
        conn = None
        try:
            if method == "GET" and path in STATIC:
                name, ctype = STATIC[path]
                return self._send(200, (WEB / name).read_bytes(), ctype)
            conn = connect()
            if method == "GET" and path == "/api/rev":
                return self._send(200, {"rev": get_rev(conn)})
            if method == "GET" and path == "/api/tasks":
                archived = qs.get("archived", ["0"])[0] == "1"
                return self._send(200, {"rev": get_rev(conn), "tasks": list_tasks(conn, archived=archived),
                                        "areas": list_areas(conn), "done_7d": done_since(conn, 7),
                                        "today": dt.date.today().isoformat()})
            if method == "GET" and path == "/api/stats":
                return self._send(200, stats(conn))
            if method == "GET" and path == "/api/activity":
                return self._send(200, {"events": activity(conn, int(qs.get("limit", ["50"])[0]))})
            if method == "POST" and path == "/api/tasks":
                b = self._body()
                text = b.get("text") or b.get("title")
                t = create_task(conn, text, self.actor, status=b.get("status") or "todo",
                                priority=b.get("priority"), area=b.get("area"), due=b.get("due"),
                                notes=b.get("notes", ""), quick="text" in b)
                return self._send(201, t)
            if method == "POST" and path == "/api/archive-done":
                return self._send(200, {"archived": archive_done(conn, self.actor)})
            m = TASK_RE.match(path)
            if m:
                tid, sub = int(m.group(1)), m.group(2)
                if method == "GET" and not sub:
                    return self._send(200, get_task(conn, tid, with_events=True))
                if method == "PATCH" and not sub:
                    b = self._body()
                    allowed = {k: b[k] for k in ("title", "notes", "status", "priority", "area", "due", "position") if k in b}
                    return self._send(200, update_task(conn, tid, self.actor, **allowed))
                if method == "DELETE" and not sub:
                    return self._send(200, delete_task(conn, tid, self.actor))
                if method == "POST" and sub == "comments":
                    return self._send(201, add_comment(conn, tid, self._body().get("text"), self.actor))
                if method == "POST" and sub == "archive":
                    return self._send(200, set_archived(conn, tid, bool(self._body().get("archived", True)), self.actor))
            return self._send(404, {"error": "Ruta desconocida."})
        except NotFound as e:
            return self._send(404, {"error": str(e)})
        except (ValueError, json.JSONDecodeError) as e:
            return self._send(400, {"error": str(e)})
        except Exception as e:
            traceback.print_exc()
            return self._send(500, {"error": f"Error interno: {e}"})
        finally:
            if conn is not None:
                conn.close()


def serve():
    connect().close()
    try:
        srv = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as e:
        print(f"No pude abrir el puerto {PORT}: {e}", file=sys.stderr)
        sys.exit(1)
    srv.daemon_threads = True
    threading.Thread(target=_backup_loop, daemon=True).start()
    if MD_PATH is not None:
        threading.Thread(target=_md_loop, daemon=True).start()
    print(f"[{now_iso()}] Tablero en {URL}  (datos: {DB_PATH}; espejo: {MD_PATH or 'desactivado'})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


# --------------------------------------------------------------------------
# Línea de comandos
# --------------------------------------------------------------------------

def _id(v) -> int:
    s = str(v).strip().lstrip("#")
    if not s.isdigit():
        raise argparse.ArgumentTypeError(f"«{v}» no es un número de tarjeta.")
    return int(s)


def _line(t: dict, today=None) -> str:
    bits = [f"#{t['id']:<4} {t['title']}"]
    extra = []
    if t["area"]:
        extra.append(t["area"])
    if t["priority"] != 2:
        extra.append(PRIO_LABEL[t["priority"]])
    if t["due"] and t["status"] != "done":
        extra.append(due_phrase(t["due"], today))
    if t["status"] == "done" and t.get("completed_at"):
        extra.append(f"cerrada {fmt_date(t['completed_at'])}")
    if t.get("created_by") == "hermes":
        extra.append("creada por Hermes")
    if t.get("n_comments"):
        extra.append(f"{t['n_comments']} nota{'s' if t['n_comments'] != 1 else ''}")
    if extra:
        bits.append("   [" + ", ".join(extra) + "]")
    return "".join(bits)


def _confirm(verb: str, t: dict) -> str:
    extra = [t["status_label"]]
    if t["area"]:
        extra.append(t["area"])
    if t["priority"] != 2:
        extra.append(f"prioridad {t['priority_label'].lower()}")
    if t["due"]:
        extra.append(f"vence {fmt_date(t['due'])}")
    return f"{verb} #{t['id']} «{t['title']}» ({', '.join(extra)})"


def _event_text(e: dict) -> str:
    who = actor_label(e["actor"])
    ref = f"#{e['task_id']} «{e['title']}»"
    k = e["kind"]
    if k == "created":
        return f"{who} creó {ref} en {STATUS_LABEL.get(e['to_status'], e['to_status'])}"
    if k == "moved":
        return f"{who} movió {ref} de {STATUS_LABEL.get(e['from_status'])} a {STATUS_LABEL.get(e['to_status'])}"
    if k == "edited":
        return f"{who} editó {ref}: {e['detail']}"
    if k == "comment":
        return f"{who} anotó en {ref}: {e['detail']}"
    if k == "archived":
        return f"{who} archivó {ref}"
    if k == "restored":
        return f"{who} restauró {ref}"
    if k == "deleted":
        return f"{who} eliminó {ref}"
    return f"{who} {k} {ref}"


def _print_json(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_resumen(conn, as_json=False):
    s = stats(conn)
    if as_json:
        s = {k: v for k, v in s.items() if k != "activity"}
        return _print_json(s)
    c = s["counts"]
    print(f"Tablero al {fmt_date(s['today'])}")
    print(f"Abiertas: {s['open']}  (Backlog {c['backlog']}, Por hacer {c['todo']}, "
          f"En curso {c['doing']}, En espera {c['waiting']})")
    print(f"Últimos 7 días: {s['done_7d']} cerradas, {s['created_7d']} creadas")
    if s["cycle_median_days"] is not None:
        print(f"Ciclo mediano (30 días, {s['cycle_sample']} tarjetas): {fmt_num(s['cycle_median_days'])} días")
    if s["overdue"]:
        print(f"\nVencidas ({len(s['overdue'])}):")
        for t in s["overdue"]:
            print("  " + _line(t))
    if s["due_soon"]:
        print(f"\nVencen en los próximos 7 días ({len(s['due_soon'])}):")
        for t in s["due_soon"]:
            print("  " + _line(t))
    doing = [t for t in s["aging"] if t["status"] == "doing"]
    waiting = [t for t in s["aging"] if t["status"] == "waiting"]
    if doing:
        print(f"\nEn curso ({len(doing)}):")
        for t in doing:
            print(f"  {_line(t)}   desde hace {fmt_num(t['days_in_status'])} d")
    if waiting:
        print(f"\nEn espera ({len(waiting)}):")
        for t in waiting:
            print(f"  {_line(t)}   esperando hace {fmt_num(t['days_in_status'])} d")
    if not s["open"]:
        print("\nNo hay tarjetas abiertas.")


def cmd_ls(conn, args):
    if args.archivadas:
        rows = list_tasks(conn, status=args.estado, area=args.area, archived=True, q=args.buscar)
    else:
        rows = list_tasks(conn, status=args.estado, area=args.area, q=args.buscar)
        if not args.todas and not args.estado:
            limit = (dt.datetime.now() - dt.timedelta(days=7)).isoformat()
            rows = [r for r in rows if r["status"] != "done" or (r["completed_at"] or "") >= limit]
    if args.json:
        return _print_json(rows)
    if not rows:
        print("No hay tarjetas que coincidan.")
        return
    today = dt.date.today()
    for s in STATUSES:
        group = [r for r in rows if r["status"] == s]
        if not group:
            continue
        if s == "done":
            group.sort(key=lambda r: r["completed_at"] or "", reverse=True)
        title = STATUS_LABEL[s] + (" (últimos 7 días)" if s == "done" and not args.todas and not args.estado and not args.archivadas else "")
        print(f"\n{title} — {len(group)}")
        for r in group:
            print("  " + _line(r, today))


def cmd_ver(conn, tid, as_json=False):
    t = get_task(conn, tid, with_events=True)
    if as_json:
        return _print_json(t)
    print(f"#{t['id']} {t['title']}")
    print(f"Estado: {t['status_label']}   Prioridad: {t['priority_label']}   Área: {t['area'] or 'sin área'}")
    print(f"Vence: {fmt_date(t['due']) + ' (' + due_phrase(t['due']) + ')' if t['due'] else 'sin fecha'}")
    print(f"Creada por {actor_label(t['created_by'])} el {fmt_dt(t['created_at'])}"
          + (f"   Cerrada el {fmt_dt(t['completed_at'])}" if t['completed_at'] else ""))
    if t["archived"]:
        print("Archivada.")
    if t["notes"]:
        print("\nNotas:\n" + t["notes"])
    print("\nHistorial:")
    for e in t["events"]:
        print(f"  {fmt_dt(e['at'])}  {_event_text(e)}")


def build_parser() -> argparse.ArgumentParser:
    actor_default = os.environ.get("TABLERO_ACTOR", "sergio")
    who = argparse.ArgumentParser(add_help=False)
    who.add_argument("--por", default=actor_default, metavar="QUIEN",
                     help="quién hace el cambio: sergio (por defecto) o hermes")
    js = argparse.ArgumentParser(add_help=False)
    js.add_argument("--json", action="store_true", help="salida en JSON")

    p = argparse.ArgumentParser(
        prog="tablero",
        description="Kanban personal de Sergio, compartido con Hermes. Interfaz: " + URL,
        epilog="Estados: backlog, por-hacer, en-curso, en-espera, hecho. "
               "Fechas: DD-MM-AAAA, DD-MM, hoy, mañana, viernes, +3, fin-de-mes.",
    )
    sub = p.add_subparsers(dest="cmd", metavar="comando")

    a = sub.add_parser("nueva", aliases=["add", "agregar"], parents=[who, js],
                       help="crear tarjeta (admite #área !alta @fecha en el título)")
    a.add_argument("titulo", nargs="+")
    a.add_argument("--area")
    a.add_argument("--prio", help="alta, media o baja")
    a.add_argument("--vence", help="fecha de vencimiento")
    a.add_argument("--estado", default="todo", help="columna inicial (por defecto: por-hacer)")
    a.add_argument("--notas", default="")

    l = sub.add_parser("ls", aliases=["lista", "list"], parents=[js], help="listar tarjetas abiertas")
    l.add_argument("--estado")
    l.add_argument("--area")
    l.add_argument("--buscar")
    l.add_argument("--todas", action="store_true", help="incluir todas las hechas")
    l.add_argument("--archivadas", action="store_true")

    v = sub.add_parser("ver", aliases=["show"], parents=[js], help="detalle e historial de una tarjeta")
    v.add_argument("id", type=_id)

    m = sub.add_parser("mover", aliases=["mv", "move"], parents=[who, js], help="cambiar de columna")
    m.add_argument("id", type=_id)
    m.add_argument("estado", nargs="+")

    d = sub.add_parser("hecha", aliases=["done", "hecho"], parents=[who, js], help="marcar como hecha")
    d.add_argument("ids", type=_id, nargs="+")

    e = sub.add_parser("editar", aliases=["edit"], parents=[who, js], help="editar campos")
    e.add_argument("id", type=_id)
    e.add_argument("--titulo")
    e.add_argument("--area")
    e.add_argument("--prio")
    e.add_argument("--vence", help="fecha, o 'sin' para quitarla")
    e.add_argument("--notas")
    e.add_argument("--estado")

    n = sub.add_parser("nota", aliases=["comment", "comentar"], parents=[who, js], help="agregar una nota al historial")
    n.add_argument("id", type=_id)
    n.add_argument("texto", nargs="+")

    ar = sub.add_parser("archivar", aliases=["archive"], parents=[who], help="archivar tarjetas")
    ar.add_argument("ids", type=_id, nargs="*")
    ar.add_argument("--hechas", action="store_true", help="archivar todas las de Hecho")

    r = sub.add_parser("restaurar", aliases=["restore"], parents=[who, js], help="sacar del archivo")
    r.add_argument("id", type=_id)

    b = sub.add_parser("borrar", aliases=["rm", "delete"], parents=[who], help="eliminar definitivamente")
    b.add_argument("id", type=_id)
    b.add_argument("--confirmar", action="store_true", help="obligatorio: el borrado no se puede deshacer")

    sub.add_parser("resumen", aliases=["status", "estado"], parents=[js], help="cómo va todo")

    ac = sub.add_parser("actividad", aliases=["log"], parents=[js], help="últimos cambios")
    ac.add_argument("-n", type=int, default=20)
    ac.add_argument("--de", help="filtrar por autor: sergio o hermes")

    sub.add_parser("sync", aliases=["espejo"], help="sincronizar ya con pendientes.md de Obsidian")
    sub.add_parser("serve", aliases=["servidor"], help="levantar la interfaz web")
    sub.add_parser("abrir", aliases=["open"], help="abrir la ventana del tablero")
    return p


CANON = {
    "add": "nueva", "agregar": "nueva", "lista": "ls", "list": "ls", "show": "ver", "mv": "mover", "move": "mover",
    "done": "hecha", "hecho": "hecha", "edit": "editar", "comment": "nota", "comentar": "nota",
    "archive": "archivar", "restore": "restaurar", "rm": "borrar", "delete": "borrar",
    "status": "resumen", "estado": "resumen", "log": "actividad", "servidor": "serve", "open": "abrir",
    "espejo": "sync",
}


def open_window():
    chrome = "/Applications/Google Chrome.app"
    if Path(chrome).exists():
        subprocess.run(["open", "-na", chrome, "--args", f"--app={URL}"], check=False)
    else:
        subprocess.run(["open", URL], check=False)


def main(argv=None):
    p = build_parser()
    args = p.parse_args(argv)
    cmd = CANON.get(args.cmd, args.cmd)
    if cmd is None:
        p.print_help()
        return 0
    if cmd == "serve":
        serve()
        return 0
    if cmd == "abrir":
        open_window()
        return 0
    actor = _key(getattr(args, "por", "sergio") or "sergio")
    as_json = getattr(args, "json", False)
    conn = connect()
    try:
        if cmd == "nueva":
            t = create_task(conn, " ".join(args.titulo), actor, status=args.estado, priority=args.prio,
                            area=args.area, due=args.vence, notes=args.notas)
            _print_json(t) if as_json else print(_confirm("Creada", t))
        elif cmd == "ls":
            cmd_ls(conn, args)
        elif cmd == "ver":
            cmd_ver(conn, args.id, as_json)
        elif cmd == "mover":
            t = update_task(conn, args.id, actor, status=" ".join(args.estado))
            _print_json(t) if as_json else print(_confirm("Movida", t))
        elif cmd == "hecha":
            for tid in args.ids:
                t = update_task(conn, tid, actor, status="done")
                _print_json(t) if as_json else print(_confirm("Hecha", t))
        elif cmd == "editar":
            fields = {"title": args.titulo, "area": args.area, "priority": args.prio,
                      "notes": args.notas, "status": args.estado}
            if args.vence is not None:
                fields["due"] = args.vence
            t = update_task(conn, args.id, actor, **fields)
            _print_json(t) if as_json else print(_confirm("Actualizada", t))
        elif cmd == "nota":
            t = add_comment(conn, args.id, " ".join(args.texto), actor)
            _print_json(t) if as_json else print(f"Nota agregada a #{t['id']} «{t['title']}»")
        elif cmd == "archivar":
            if args.hechas:
                print(f"Archivadas {archive_done(conn, actor)} tarjetas de Hecho")
            if not args.ids and not args.hechas:
                print("Indica qué tarjetas archivar (números) o usa --hechas.", file=sys.stderr)
                return 2
            for tid in args.ids:
                t = set_archived(conn, tid, True, actor)
                print(f"Archivada #{t['id']} «{t['title']}»")
        elif cmd == "restaurar":
            t = set_archived(conn, args.id, False, actor)
            _print_json(t) if as_json else print(_confirm("Restaurada", t))
        elif cmd == "borrar":
            if not args.confirmar:
                t = get_task(conn, args.id)
                print(f"Para eliminar #{t['id']} «{t['title']}» definitivamente agrega --confirmar. "
                      "Si solo quieres sacarla de la vista, usa: tablero archivar " + str(t["id"]), file=sys.stderr)
                return 2
            t = delete_task(conn, args.id, actor)
            print(f"Eliminada #{t['id']} «{t['title']}»")
        elif cmd == "resumen":
            cmd_resumen(conn, as_json)
        elif cmd == "sync":
            if MD_PATH is None:
                print("El espejo está desactivado (TABLERO_MD vacío).")
            else:
                print(md_sync(conn, force=True) or f"{MD_PATH.name} ya estaba al día.")
        elif cmd == "actividad":
            evs = activity(conn, args.n, _key(args.de) if args.de else None)
            if as_json:
                _print_json(evs)
            else:
                for e in evs:
                    print(f"{fmt_dt(e['at'])}  {_event_text(e)}")
                if not evs:
                    print("Sin actividad todavía.")
        return 0
    except (ValueError, NotFound) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
