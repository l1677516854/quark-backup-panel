# -*- coding: utf-8 -*-
"""SQLite 数据访问层"""
import sqlite3
import threading
from contextlib import contextmanager

from . import timeutil
from .config import DB_PATH

_lock = threading.Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    must_change INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    mode TEXT NOT NULL,
    trigger_type TEXT NOT NULL DEFAULT 'manual',
    status TEXT NOT NULL DEFAULT 'running',
    files_new INTEGER NOT NULL DEFAULT 0,
    files_skipped INTEGER NOT NULL DEFAULT 0,
    files_failed INTEGER NOT NULL DEFAULT 0,
    bytes_transferred INTEGER NOT NULL DEFAULT 0,
    error TEXT NOT NULL DEFAULT '',
    log_file TEXT NOT NULL DEFAULT ''
);
-- 定时任务每次触发/跳过都留痕。以前「定时没跑」只能靠飞书告警，
-- 飞书一坏就完全没证据，现在面板上直接能看原因。
CREATE TABLE IF NOT EXISTS schedule_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    event TEXT NOT NULL DEFAULT 'tick',
    outcome TEXT NOT NULL DEFAULT 'skipped',
    reason TEXT NOT NULL DEFAULT ''
);
"""


@contextmanager
def get_db():
    with _lock:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def init_db():
    with get_db() as conn:
        conn.executescript(_SCHEMA)
        # 进程重启后，上次遗留的 running 记录不可能还有活进程在跑
        # （rclone 子进程随面板进程一起消失），统一标记为中断，避免历史里
        # 永远挂着一条「运行中」，也避免误以为并发锁还被占用。
        conn.execute(
            "UPDATE runs SET finished_at=?, status='failed', "
            "error=COALESCE(NULLIF(error,''),'面板重启，任务被中断') "
            "WHERE status='running'", (timeutil.now_text(),))


def cfg_get(key, default=""):
    with get_db() as conn:
        row = conn.execute("SELECT value FROM config WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default


def cfg_set(key, value):
    with get_db() as conn:
        conn.execute(
            "INSERT INTO config(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def cfg_all():
    with get_db() as conn:
        return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM config")}


def add_schedule_event(event, outcome, reason=""):
    """记录一次定时触发或跳过；只保留最近 200 条。"""
    with get_db() as conn:
        conn.execute(
            "INSERT INTO schedule_events(at,event,outcome,reason) VALUES(?,?,?,?)",
            (timeutil.now_text(), str(event)[:32], str(outcome)[:32], str(reason)[:500]))
        conn.execute(
            "DELETE FROM schedule_events WHERE id NOT IN "
            "(SELECT id FROM schedule_events ORDER BY id DESC LIMIT 200)")


def list_schedule_events(limit=10):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, at, event, outcome, reason FROM schedule_events "
            "ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
    return [dict(r) for r in rows]


def today_scheduled_runs():
    """今天（北京时间）已经实际启动过的定时备份次数。"""
    with get_db() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM runs WHERE trigger_type='scheduled' "
            "AND substr(started_at,1,10)=?", (timeutil.today(),)).fetchone()
    return int(row["n"]) if row else 0
