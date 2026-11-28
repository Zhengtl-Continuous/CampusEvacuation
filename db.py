import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime

from config import DB_PATH

_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS building (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    btype TEXT,
    campus TEXT,
    length REAL NOT NULL,
    width REAL NOT NULL,
    max_people INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT '启用',
    remark TEXT,
    row_ver INTEGER NOT NULL DEFAULT 1,
    updated_by TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS exit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    building_id INTEGER NOT NULL REFERENCES building(id),
    name TEXT NOT NULL,
    side TEXT NOT NULL,
    pos REAL NOT NULL,
    width REAL NOT NULL,
    capacity INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT '启用',
    row_ver INTEGER NOT NULL DEFAULT 1,
    updated_by TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS crowd (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    activity TEXT NOT NULL,
    building_id INTEGER NOT NULL REFERENCES building(id),
    org_unit TEXT NOT NULL,
    people INTEGER NOT NULL,
    ctype TEXT,
    distribution TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '草稿',
    creator TEXT,
    row_ver INTEGER NOT NULL DEFAULT 1,
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS plan (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_no TEXT NOT NULL,
    version INTEGER NOT NULL,
    name TEXT NOT NULL,
    building_id INTEGER NOT NULL REFERENCES building(id),
    crowd_id INTEGER NOT NULL REFERENCES crowd(id),
    open_exits TEXT NOT NULL,
    strategy TEXT NOT NULL,
    allocation TEXT,
    delay REAL NOT NULL DEFAULT 0,
    remark TEXT,
    status TEXT NOT NULL DEFAULT '草稿',
    creator TEXT,
    row_ver INTEGER NOT NULL DEFAULT 1,
    created_at TEXT,
    updated_at TEXT,
    UNIQUE (plan_no, version)
);

CREATE TABLE IF NOT EXISTS simulation (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_no TEXT NOT NULL UNIQUE,
    batch_no TEXT NOT NULL,
    plan_id INTEGER NOT NULL REFERENCES plan(id),
    crowd_id INTEGER NOT NULL REFERENCES crowd(id),
    building_id INTEGER NOT NULL REFERENCES building(id),
    duration REAL NOT NULL,
    dt REAL NOT NULL,
    cell REAL NOT NULL,
    status TEXT NOT NULL DEFAULT '排队中',
    progress REAL DEFAULT 0,
    retries INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    request_token TEXT NOT NULL,
    result TEXT,
    result_file TEXT,
    cost REAL,
    creator TEXT,
    row_ver INTEGER NOT NULL DEFAULT 1,
    created_at TEXT,
    started_at TEXT,
    finished_at TEXT,
    status_at TEXT,
    UNIQUE (request_token, plan_id)
);

CREATE TABLE IF NOT EXISTS bottleneck (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sim_id INTEGER NOT NULL REFERENCES simulation(id),
    code TEXT NOT NULL,
    x REAL, y REAL,
    area TEXT,
    peak_density REAL,
    avg_density REAL,
    duration REAL,
    cells INTEGER,
    level TEXT,
    status TEXT NOT NULL DEFAULT '待标记',
    suggestion TEXT,
    marker TEXT,
    marked_at TEXT,
    row_ver INTEGER NOT NULL DEFAULT 1,
    UNIQUE (sim_id, code)
);

CREATE TABLE IF NOT EXISTS sys_user (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    org_unit TEXT,
    pwd_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '启用',
    fail_count INTEGER NOT NULL DEFAULT 0,
    lock_until TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS flow_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    biz_type TEXT NOT NULL,
    biz_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    from_status TEXT,
    to_status TEXT,
    operator TEXT,
    opinion TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT,
    role TEXT,
    action TEXT NOT NULL,
    target TEXT,
    result TEXT,
    detail TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS attachment (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    biz_type TEXT NOT NULL,
    biz_id INTEGER NOT NULL,
    file_name TEXT NOT NULL,
    path TEXT NOT NULL,
    uploader TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS sys_param (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE INDEX IF NOT EXISTS idx_exit_b ON exit(building_id);
CREATE INDEX IF NOT EXISTS idx_crowd_b ON crowd(building_id);
CREATE INDEX IF NOT EXISTS idx_plan_c ON plan(crowd_id);
CREATE INDEX IF NOT EXISTS idx_sim_plan ON simulation(plan_id);
CREATE INDEX IF NOT EXISTS idx_bn_sim ON bottleneck(sim_id);
CREATE INDEX IF NOT EXISTS idx_flow ON flow_log(biz_type, biz_id);
"""


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def conn():
    # sqlite 的连接不能跨线程用，所以每个线程各自一个
    c = getattr(_local, "c", None)
    if c is None:
        c = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        c.execute("PRAGMA journal_mode = WAL")
        _local.c = c
    return c


def use_db(path):
    """切换数据库文件，主要给测试用：关掉当前线程的连接，之后的连接都连到新文件"""
    global DB_PATH
    c = getattr(_local, "c", None)
    if c is not None:
        c.close()
        _local.c = None
    DB_PATH = path


def init_db():
    conn().executescript(SCHEMA)


@contextmanager
def tx():
    c = conn()
    c.execute("BEGIN IMMEDIATE")
    try:
        yield c
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise


def q(sql, args=()):
    return [dict(r) for r in conn().execute(sql, args).fetchall()]


def q1(sql, args=()):
    r = conn().execute(sql, args).fetchone()
    return dict(r) if r else None


def val(sql, args=()):
    r = conn().execute(sql, args).fetchone()
    return r[0] if r else None


def exe(sql, args=()):
    cur = conn().execute(sql, args)
    return cur.lastrowid if sql.lstrip().upper().startswith("INSERT") else cur.rowcount


def page(sql, args=(), page_no=1, size=20):
    total = val(f"SELECT COUNT(*) FROM ({sql})", args)
    rows = q(f"{sql} LIMIT ? OFFSET ?", tuple(args) + (size, (page_no - 1) * size))
    return rows, total
