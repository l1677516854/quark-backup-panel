# -*- coding: utf-8 -*-
"""远程升级：升级凭据与升级记录的本地持久化。

单独放一个 JSON 文件（DATA_DIR/upgrade.json），不动业务数据库的表结构，
这样升级包替换 app/ 目录时不会碰到历史数据，回滚也不需要迁移 schema。
"""
import base64
import datetime
import json
import os
import secrets
import threading

from . import config

_lock = threading.Lock()
_FILE = os.path.join(config.DATA_DIR, "upgrade.json")
_LOG = os.path.join(config.LOG_DIR, "upgrade.log")
MAX_HISTORY = 20


def _default():
    return {"token": "", "token_created_at": "", "history": []}


def _read():
    if not os.path.isfile(_FILE):
        return _default()
    try:
        with open(_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return _default()
        data.setdefault("token", "")
        data.setdefault("token_created_at", "")
        data.setdefault("history", [])
        return data
    except (OSError, ValueError):
        return _default()


def _write(data):
    tmp = _FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, _FILE)
    try:
        os.chmod(_FILE, 0o600)
    except OSError:
        pass


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_token(create=True):
    """首次调用自动生成令牌；verify 时传 create=False 避免凭空建凭据。"""
    with _lock:
        data = _read()
        if not data["token"] and create:
            data["token"] = secrets.token_hex(24)
            data["token_created_at"] = now()
            _write(data)
            log("首次生成远程升级令牌")
        return data["token"]


def reset_token():
    with _lock:
        data = _read()
        data["token"] = secrets.token_hex(24)
        data["token_created_at"] = now()
        _write(data)
        log("远程升级令牌已重置")
        return data["token"]


def verify_token(candidate):
    if not candidate:
        return False
    return secrets.compare_digest(str(candidate), get_token(create=False))


def token_info():
    data = _read()
    return {"set": bool(data["token"]), "created_at": data.get("token_created_at", "")}


def add_history(entry):
    with _lock:
        data = _read()
        item = dict(entry)
        item.setdefault("time", now())
        data["history"] = [item] + data["history"][:MAX_HISTORY - 1]
        _write(data)
    log("%s：%s" % (item.get("action", "升级"), item.get("result", "")))
    return item


def history():
    return _read()["history"]


def last():
    rows = history()
    return rows[0] if rows else None


def log(msg):
    try:
        with open(_LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (now(), msg))
    except OSError:
        pass


def tail(n=80):
    try:
        with open(_LOG, "r", encoding="utf-8") as f:
            return [line.rstrip("\n") for line in f.readlines()[-n:]]
    except OSError:
        return []


def decode_note(raw):
    """HTTP header 不能带中文，发布器把备注做 base64 后放在 X-Upgrade-Note。"""
    if not raw:
        return ""
    try:
        padded = raw + "=" * (-len(raw) % 4)
        return base64.b64decode(padded).decode("utf-8")[:200]
    except Exception:
        return ""
