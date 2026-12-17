# -*- coding: utf-8 -*-
"""把本项目打成群晖 DSM 7 的【原生 .spk】。

与旧版入口套件的区别：不依赖 Docker / Container Manager / SSH。
套件自带纯 Python 依赖、OpenList 与 rclone 的 Linux 二进制，
由 scripts/start-stop-status 直接拉起两个原生进程（run-as: package）。

前置：
  python spk/fetch_bins.py  或  手工把二进制放到 spk/_bins/<arch>/
  Linux 容器里生成 spk/_vendor38/（纯 Python 依赖，兼容 Python 3.8+）

用法：python spk/build_spk.py [--arch amd64]
产物：../../quark-backup-panel.spk
"""
import gzip
import hashlib
import io
import math
import os
import secrets
import struct
import sys
import tarfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PARENT = os.path.dirname(ROOT)
OUTPUT = os.path.join(PARENT, "quark-backup-panel.spk")

PKG_NAME = "QuarkBackup"
TARGET = "/var/packages/%s/target" % PKG_NAME
PROJECT_DIR = TARGET + "/project"
ARCH = "amd64"                      # Intel Xeon D-1521 => x86_64
if "--arch" in sys.argv:
    ARCH = sys.argv[sys.argv.index("--arch") + 1]

BINS = os.path.join(HERE, "_bins", ARCH)
VENDOR = ""
for candidate in ("_vendor_py38b", "_vendor_py38", "_vendor38", "_vendor"):
    p = os.path.join(HERE, candidate)
    if os.path.isfile(os.path.join(p, "fastapi", "__init__.py")):
        VENDOR = p
        break
if not VENDOR:
    raise SystemExit("没有可用的 vendor 目录（需在 Linux 容器里生成纯 Python 依赖）")

MTIME = 1763200000
SKIP_DIRS = {"__pycache__", ".git", "data", "demo-backup"}
SKIP_SUFFIX = (".pyc", ".pyo", ".db", ".log", ".spk", ".zip")


# ---------------------------------------------------------------- 图标 PNG
def _chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def png_icon(size):
    rows = []
    for y in range(size):
        row = bytearray()
        v = (y + 0.5) / size
        for x in range(size):
            u = (x + 0.5) / size
            qx = abs(u - 0.5) - 0.32
            qy = abs(v - 0.5) - 0.32
            sdf = math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - 0.14
            if sdf > 0:
                row += bytes((0, 0, 0, 0))
                continue
            shaft = 0.465 <= u <= 0.535 and 0.28 <= v <= 0.60
            arrow = (0.58 <= v <= 0.74 and
                     abs(u - 0.5) <= 0.13 * (0.74 - v) / 0.16)
            tray = 0.26 <= u <= 0.74 and 0.77 <= v <= 0.83
            color = (255, 255, 255, 255) if (shaft or arrow or tray) else (26, 111, 238, 255)
            row += bytes(color)
        rows.append(bytes(row))
    raw = b"".join(b"\x00" + r for r in rows)
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(raw, 9)) + _chunk(b"IEND", b""))


# ---------------------------------------------------------------- 工具
def add(tar, name, data=b"", mode=0o644, is_dir=False):
    info = tarfile.TarInfo(name)
    info.mode = mode
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    info.mtime = MTIME
    if is_dir:
        info.type = tarfile.DIRTYPE
        info.size = 0
        tar.addfile(info)
    else:
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))


def _walk(base, prefix=""):
    out = []
    for root, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            if f.endswith(SKIP_SUFFIX):
                continue
            full = os.path.join(root, f)
            rel = os.path.relpath(full, base).replace("\\", "/")
            out.append((prefix + rel, full))
    return sorted(out)


def collect_runtime():
    """原生版只需要 app/、static/ 和依赖声明，不要任何容器文件。"""
    out = []
    for sub in ("app", "static"):
        out += _walk(os.path.join(ROOT, sub), sub + "/")
    req = os.path.join(ROOT, "requirements-native.txt")
    if not os.path.isfile(req):
        raise SystemExit("缺少 requirements-native.txt")
    out.append(("requirements-native.txt", req))
    return sorted(out)


def collect_vendor():
    if not os.path.isdir(VENDOR):
        raise SystemExit("缺少纯 Python 依赖目录：%s" % VENDOR)
    out = _walk(VENDOR)
    compiled = [r for r, _ in out if r.endswith((".so", ".pyd"))]
    if compiled:
        # backports.zoneinfo 的 _czoneinfo 只是可选 C 加速，
        # 它的 __init__.py 有 `except ImportError: from ._zoneinfo import ZoneInfo` 回退。
        print("跳过可选 C 加速扩展（有纯 Python 回退）：%s" % compiled)
    return [(r, f) for r, f in out if not r.endswith((".so", ".pyd"))]


def preflight():
    for name in ("openlist", "rclone"):
        p = os.path.join(BINS, name)
        if not os.path.isfile(p) or os.path.getsize(p) < 10 * 1024 * 1024:
            raise SystemExit("缺少 %s 架构的 %s 二进制：%s" % (ARCH, name, p))
    if not os.path.isfile(os.path.join(HERE, "package", "bin", "runtime.sh")):
        raise SystemExit("缺少 runtime.sh")
    env = ("# 原生套件配置（改完需在套件中心停用再启用）\n"
           "# NAS 共享文件夹的父目录；面板「浏览 NAS 目录」从这里开始列。\n"
           "NAS_ROOT_PATH=/volume1\n"
           "# OpenList 管理密码（打包时随机生成，仅本机内网使用）\n"
           "OPENLIST_ADMIN_PASS=%s\n" % PASSWORD)
    return env


# ---------------------------------------------------------------- package.tgz
def build_tgz():
    env = preflight()
    deploy = open(os.path.join(HERE, "package", "DEPLOY.txt"), "rb").read()
    buf = io.BytesIO()
    # 流式写 gzip：避免把 230MB 未压缩 tar 一次性堆在内存里
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=6, mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as t:
            add(t, "project", is_dir=True, mode=0o755)
            for rel, full in collect_runtime():
                add(t, "project/" + rel, open(full, "rb").read())
            # 0600 会让以系统内部用户运行的 runtime.sh 读不到 OpenList 密码，
            # 导致面板与 OpenList 的管理密码不一致；这里是本机内部服务的随机密码。
            add(t, "project/.env", env.encode("utf-8"), 0o644)
            add(t, "bin", is_dir=True, mode=0o755)
            add(t, "bin/runtime.sh",
                open(os.path.join(HERE, "package", "bin", "runtime.sh"), "rb").read(), 0o755)
            add(t, "bin/" + ARCH, is_dir=True, mode=0o755)
            for name in ("openlist", "rclone"):
                add(t, "bin/%s/%s" % (ARCH, name),
                    open(os.path.join(BINS, name), "rb").read(), 0o755)
            add(t, "vendor", is_dir=True, mode=0o755)
            for rel, full in collect_vendor():
                add(t, "vendor/" + rel, open(full, "rb").read())
            add(t, "DEPLOY.txt", deploy)
    return buf.getvalue()


# ---------------------------------------------------------------- .spk
def build_spk(tgz):
    md5 = hashlib.md5(tgz).hexdigest()
    info = open(os.path.join(HERE, "INFO.tpl"), encoding="utf-8").read().format(checksum=md5)
    license_txt = open(os.path.join(HERE, "LICENSE"), "rb").read()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as t:
        add(t, "INFO", info.encode("utf-8"))
        add(t, "LICENSE", license_txt)
        add(t, "PACKAGE_ICON.PNG", png_icon(64))
        add(t, "PACKAGE_ICON_256.PNG", png_icon(256))
        add(t, "package.tgz", tgz)
        add(t, "scripts", is_dir=True, mode=0o755)
        for name in sorted(os.listdir(os.path.join(HERE, "scripts"))):
            p = os.path.join(HERE, "scripts", name)
            if os.path.isfile(p):
                add(t, "scripts/" + name, open(p, "rb").read(), 0o755)
        add(t, "conf", is_dir=True, mode=0o755)
        add(t, "conf/privilege",
            open(os.path.join(HERE, "conf", "privilege"), "rb").read())
    return buf.getvalue(), md5


PASSWORD = None


def main():
    global PASSWORD
    # 覆盖安装已部署的套件时必须沿用旧密码：OpenList 数据目录里的 admin
    # 是首次启动按 .env 建的，换密码不会自动生效，面板会连不上 OpenList。
    # 重新打包时显式传 OPENLIST_PASS=<上一次的密码> 即可保持一致。
    PASSWORD = os.getenv("OPENLIST_PASS") or secrets.token_hex(12)
    tgz = build_tgz()
    spk, md5 = build_spk(tgz)
    with open(OUTPUT, "wb") as f:
        f.write(spk)
    print("产物        : %s" % OUTPUT)
    print("形态        : 原生 .spk 2.1.2（不依赖 Docker / Container Manager，支持远程升级）")
    print("目标架构    : %s  (uname -m: x86_64)" % ARCH)
    print("大小        : %.1f MB" % (len(spk) / 1048576.0))
    print("SHA256      : %s" % hashlib.sha256(spk).hexdigest())
    print("checksum    : %s" % md5)
    print("OpenList密码: %s" % PASSWORD)


if __name__ == "__main__":
    main()
