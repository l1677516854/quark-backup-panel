# -*- coding: utf-8 -*-
"""全局配置：路径与环境变量"""
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.getenv("DATA_DIR", os.path.join(BASE_DIR, "data"))
LOG_DIR = os.path.join(DATA_DIR, "logs")
DB_PATH = os.path.join(DATA_DIR, "panel.db")

# 远程升级覆盖层：原生套件的安装目录属 root，套件用户不可写。
# 升级后的代码放在 DATA_DIR/code（运行时自己创建、一定可写），由启动脚本用
# --app-dir / PYTHONPATH 优先加载；没有升级包时仍用安装目录里的原版代码。
CODE_DIR = os.getenv("CODE_DIR", BASE_DIR)

# NAS 挂载根（容器内路径）。compose 把 NAS 共享文件夹的父目录整体 bind 到 /nas，
# 面板目录树从这里开始列，用户可选任意共享文件夹或其子目录作为备份目标。
BACKUP_ROOT = os.getenv("BACKUP_ROOT", "/nas")

# OpenList 容器地址与管理员账号（安装脚本统一生成）
OPENLIST_URL = os.getenv("OPENLIST_URL", "http://openlist:5244")
OPENLIST_ADMIN_USER = os.getenv("OPENLIST_ADMIN_USER", "admin")
OPENLIST_ADMIN_PASS = os.getenv("OPENLIST_ADMIN_PASS", "")

# OpenList 中夸克存储的挂载路径（面板自动创建/更新）
QUARK_MOUNT_PATH = os.getenv("QUARK_MOUNT_PATH", "/quark")

# rclone 可执行文件。容器版用 PATH 里的 rclone；原生 .spk 版由启动脚本
# 指向套件内的二进制（按 NAS CPU 架构选择），两者共用同一套同步代码。
RCLONE_BIN = os.getenv("RCLONE_BIN", "rclone")

PANEL_PORT = int(os.getenv("PANEL_PORT", "8600"))
DEFAULT_ADMIN_PASSWORD = "admin123456"
TOKEN_TTL_SECONDS = 7 * 24 * 3600

# 远程升级：BASE_DIR 就是面板代码目录；原生套件的启停脚本在它的上一级 bin/ 下。
# 容器版 / 本机开发没有这个脚本时，升级只替换文件、不自动重启（返回提示）。
UPGRADE_RUNTIME = os.getenv(
    "UPGRADE_RUNTIME", os.path.join(os.path.dirname(BASE_DIR), "bin", "runtime.sh"))
UPGRADE_MAX_BYTES = int(os.getenv("UPGRADE_MAX_BYTES", str(64 * 1024 * 1024)))

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)
