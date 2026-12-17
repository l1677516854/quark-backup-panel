# -*- coding: utf-8 -*-
"""运行历史、统计与日志查看"""
import os

from fastapi import APIRouter, HTTPException, Query

from .. import config
from ..auth import require_login
from ..db import get_db

router = APIRouter(prefix="/history", tags=["历史"])

_COLS = ("id, started_at, finished_at, mode, trigger_type, status, files_new, "
         "files_skipped, files_failed, bytes_transferred, error, log_file")


@router.get("")
def history(limit: int = Query(default=50, le=500), _: int = require_login):
    with get_db() as conn:
        rows = conn.execute("SELECT %s FROM runs ORDER BY id DESC LIMIT ?" % _COLS,
                            (limit,)).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.get("/stats")
def stats(_: int = require_login):
    with get_db() as conn:
        total = conn.execute("SELECT COUNT(*) AS c FROM runs").fetchone()["c"]
        success = conn.execute("SELECT COUNT(*) AS c FROM runs WHERE status='success'").fetchone()["c"]
        failed = conn.execute("SELECT COUNT(*) AS c FROM runs WHERE status='failed'").fetchone()["c"]
        transferred = conn.execute(
            "SELECT COALESCE(SUM(bytes_transferred),0) AS b FROM runs WHERE status='success'"
        ).fetchone()["b"]
        last = conn.execute(
            "SELECT %s FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1" % _COLS
        ).fetchone()
    return {"total": total, "success": success, "failed": failed,
            "bytes_transferred": transferred, "last": dict(last) if last else None}


@router.get("/{run_id}/log")
def run_log(run_id: int, _: int = require_login):
    with get_db() as conn:
        row = conn.execute("SELECT log_file FROM runs WHERE id=?", (run_id,)).fetchone()
    if not row:
        raise HTTPException(404, "运行记录不存在")
    path = row["log_file"]
    if not path or not os.path.exists(path):
        return {"content": "日志文件不存在或已被清理（%s）" % path}
    size = os.path.getsize(path)
    with open(path, encoding="utf-8", errors="replace") as f:
        if size > 256 * 1024:
            f.seek(size - 256 * 1024)
            f.readline()
            content = "（日志较大，仅显示最后 256KB）\n" + f.read()
        else:
            content = f.read()
    return {"content": content, "path": path, "size": size, "log_dir": config.LOG_DIR}
