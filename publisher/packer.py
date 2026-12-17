# -*- coding: utf-8 -*-
"""把本机代码打成远端能校验的升级包（tar.gz + manifest.json）。"""
import datetime
import hashlib
import io
import json
import os
import re
import tarfile
import time

# 发布器以「双击 bat → python server.py」方式运行，目录本身就在 sys.path 里，
# 所以这里用绝对导入，避免脚本模式下相对导入失败。
import config_store

KIND = "quark-backup-panel-upgrade"
SKIP_DIRS = {"__pycache__", ".git", "data", "demo-backup", "node_modules", ".idea", ".vscode"}
SKIP_SUFFIX = (".pyc", ".pyo", ".db", ".log", ".spk", ".zip", ".tar.gz", ".tgz", ".bat")


class PackError(Exception):
    pass


def detect_version(root):
    path = os.path.join(root, "app", "__init__.py")
    try:
        with open(path, "r", encoding="utf-8") as f:
            m = re.search(r'__version__\s*=\s*["\']([^"\']+)', f.read())
        return m.group(1) if m else "unknown"
    except OSError:
        return "unknown"


def _collect(root, sub, out):
    base = os.path.join(root, *sub.split("/"))
    if os.path.isfile(base):
        out.append((sub, base))
        return
    if not os.path.isdir(base):
        raise PackError("本地代码目录里缺少 %s：%s" % (sub, base))
    for cur, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            if name.endswith(SKIP_SUFFIX):
                continue
            full = os.path.join(cur, name)
            if not os.path.isfile(full) or os.path.islink(full):
                continue
            rel = os.path.relpath(full, root).replace("\\", "/")
            out.append((rel, full))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def build(cfg):
    root = str(cfg.get("local_dir", "")).strip()
    if not root or not os.path.isdir(root):
        raise PackError("本地代码目录不存在：%s" % (root or "(空)"))
    items = []
    if cfg.get("include_app", True):
        _collect(root, "app", items)
    if cfg.get("include_static", True):
        _collect(root, "static", items)
    if cfg.get("include_requirements", True):
        _collect(root, "requirements-native.txt", items)
    if not items:
        raise PackError("没有勾选任何可发布内容")
    names = [rel for rel, _ in items]
    if not any(n.startswith(("app/", "static/")) for n in names):
        raise PackError("升级包必须包含 app/ 或 static/，请重新勾选")

    manifest = {
        "kind": KIND,
        "version": detect_version(root),
        "built_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "note": str(cfg.get("note", ""))[:200],
        "source_dir": os.path.basename(root),
        "files": names,
    }
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    name = "quark-upgrade-%s.tar.gz" % stamp
    out_dir = config_store.ensure_dist()
    path = os.path.join(out_dir, name)
    now_ts = int(time.time())
    with tarfile.open(path, "w:gz", compresslevel=6) as tf:
        for rel, full in items:
            info = tf.gettarinfo(full, arcname=rel)
            info.uid = info.gid = 0
            info.uname = info.gname = "root"
            info.mode = 0o644
            info.mtime = now_ts
            with open(full, "rb") as f:
                tf.addfile(info, f)
        raw = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
        meta = tarfile.TarInfo("manifest.json")
        meta.size = len(raw)
        meta.mode = 0o644
        meta.mtime = now_ts
        meta.uid = meta.gid = 0
        meta.uname = meta.gname = "root"
        tf.addfile(meta, io.BytesIO(raw))
    size = os.path.getsize(path)
    return {
        "path": path, "name": name, "size": size, "sha256": sha256_file(path),
        "files": len(items), "version": manifest["version"],
        "tops": sorted(set(n.split("/")[0] for n in names)),
    }
