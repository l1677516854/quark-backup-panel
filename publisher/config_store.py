# -*- coding: utf-8 -*-
"""发布程序配置：只保存在本机 publisher/config.json。"""
import json
import os
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(HERE)
CONFIG_FILE = os.path.join(HERE, "config.json")
DIST_DIR = os.path.join(HERE, "dist")
STATIC_DIR = os.path.join(HERE, "static")

_lock = threading.Lock()

# 发布器在项目里时能自动认出项目根；单独解压成独立目录时留空，
# 由使用者在页面上填一次真实代码目录，避免指到解压目录的父级。
_SUGGESTED_LOCAL = PROJECT_ROOT if os.path.isdir(os.path.join(PROJECT_ROOT, "app")) else ""

DEFAULTS = {
    "server_url": "",
    "auth_mode": "token",        # token | password
    "token": "",
    "username": "admin",
    "password": "",
    "local_dir": _SUGGESTED_LOCAL,
    "include_app": True,
    "include_static": True,
    "include_requirements": True,
    "auto_restart": True,
    "note": "",
}

KEYS = tuple(DEFAULTS.keys())


def load():
    data = dict(DEFAULTS)
    if os.path.isfile(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                for key in KEYS:
                    if key in saved:
                        data[key] = saved[key]
        except (OSError, ValueError):
            pass
    return data


def save(patch):
    with _lock:
        data = load()
        for key in KEYS:
            if key in patch:
                value = patch[key]
                if isinstance(DEFAULTS[key], bool):
                    value = bool(value)
                else:
                    value = str(value).strip() if value is not None else ""
                data[key] = value
        os.makedirs(HERE, exist_ok=True)
        tmp = CONFIG_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_FILE)
    return data


def ensure_dist():
    os.makedirs(DIST_DIR, exist_ok=True)
    return DIST_DIR
