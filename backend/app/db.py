from __future__ import annotations
import sqlite3
import threading
from contextlib import contextmanager
from app.config import DB_PATH

# 同一进程内串行化写事务：SQLite 的 DEFERRED 事务下 READ→WRITE 会互锁。
# 锁住整个 db() 段，保证「开盖账」与「完结」按到达顺序一进一出，不叠读。
_DB_LOCK = threading.Lock()

SCHEMA = '''
CREATE TABLE IF NOT EXISTS axes (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  pos REAL NOT NULL,
  soft_min REAL NOT NULL,
  soft_max REAL NOT NULL,
  vel_limit REAL NOT NULL,
  state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS commands (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  axis_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  target REAL,
  speed REAL,
  status TEXT NOT NULL,
  note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS segments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  axis_id TEXT NOT NULL,
  waypoints TEXT NOT NULL,
  status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS policy (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  soft_limit TEXT NOT NULL,
  speed_cap TEXT NOT NULL,
  estop_clears_queue INTEGER NOT NULL,
  require_interlock INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS estop (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  engaged INTEGER NOT NULL,
  reason TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS interlocks (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  closed INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS half_cut (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  command_id INTEGER,
  phase TEXT NOT NULL,
  note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL DEFAULT (datetime('now')),
  kind TEXT NOT NULL,
  detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mid_door_rule (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  mode TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mid_door_records (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  command_id INTEGER NOT NULL,
  axis_id TEXT NOT NULL,
  rule_mode TEXT NOT NULL,
  opened_at TEXT NOT NULL DEFAULT (datetime('now')),
  decision TEXT NOT NULL,
  finish_outcome TEXT,
  final_pos REAL,
  target REAL,
  detail TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS door_timeline (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL DEFAULT (datetime('now')),
  interlock_id TEXT NOT NULL,
  action TEXT NOT NULL,
  pending_cmd INTEGER,
  note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS stop_gate (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  mode TEXT NOT NULL
);
'''

# 途中开盖口径：当场作废 / 仍许完结。既有库补列、补行，不丢旧账。
MIGRATIONS = [
    ("ALTER TABLE commands ADD COLUMN mid_door_note TEXT DEFAULT ''", "commands.mid_door_note"),
    ("ALTER TABLE commands ADD COLUMN label TEXT DEFAULT ''", "commands.label"),
]


def _has_column(con, table: str, column: str) -> bool:
    cols = [r[1] for r in con.execute(f"PRAGMA table_info({table})").fetchall()]
    return column in cols


def _migrate(con: sqlite3.Connection) -> None:
    for sql, dot in MIGRATIONS:
        table, column = dot.split(".")
        if not _has_column(con, table, column):
            con.execute(sql)
    con.execute(
        "INSERT OR IGNORE INTO mid_door_rule(id, mode) VALUES (1, 'void')"
    )
    con.execute(
        "INSERT OR IGNORE INTO stop_gate(id, mode) VALUES (1, 'reject')"
    )


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    _migrate(con)
    return con


@contextmanager
def db():
    with _DB_LOCK:
        con = connect()
        con.execute("BEGIN IMMEDIATE")
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()


def rows(con, sql, args=()):
    return [dict(r) for r in con.execute(sql, args).fetchall()]


def one(con, sql, args=()):
    r = con.execute(sql, args).fetchone()
    return dict(r) if r else None


def log(con, kind: str, detail: str) -> None:
    con.execute("INSERT INTO events(kind, detail) VALUES (?, ?)", (kind, detail))
