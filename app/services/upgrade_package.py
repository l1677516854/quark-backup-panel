# -*- coding: utf-8 -*-
"""升级包校验：只接受发布器生成的 tar.gz，逐成员做安全检查后再落地。

不接受 zip 炸弹、路径穿越、符号链接、设备文件，也不允许覆盖代码目录以外的
任何东西（.env / data / vendor / bin 都不在白名单里）。
"""
import json
import os
import shutil
import tarfile

KIND = "quark-backup-panel-upgrade"
ALLOWED_TOP = {"app", "static", "requirements-native.txt", "manifest.json"}
MAX_EXTRACT_BYTES = 128 * 1024 * 1024
MAX_MEMBERS = 3000
MAX_MANIFEST_BYTES = 256 * 1024


class PackageError(Exception):
    pass


def _normalize(name):
    if not name or name.startswith("/") or "\\" in name or ":" in name or "\x00" in name:
        raise PackageError("升级包里有非法路径：%r" % name)
    norm = name.rstrip("/")
    parts = norm.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise PackageError("升级包里有越界路径：%r" % name)
    if parts[0] not in ALLOWED_TOP:
        raise PackageError("升级包里不允许的条目：%r（只允许 app/、static/、"
                           "requirements-native.txt、manifest.json）" % name)
    return norm, parts


def _read_manifest(tf, member):
    if member.size > MAX_MANIFEST_BYTES:
        raise PackageError("manifest.json 过大")
    src = tf.extractfile(member)
    if src is None:
        raise PackageError("manifest.json 读取失败")
    try:
        data = json.loads(src.read().decode("utf-8"))
    finally:
        src.close()
    if not isinstance(data, dict) or data.get("kind") != KIND:
        raise PackageError("不是本面板的升级包（kind 不匹配），拒绝安装")
    return data


def unpack(pkg_path, staging):
    """把升级包解开到 staging，返回摘要；任何一条不合规都整体拒绝。"""
    try:
        tf = tarfile.open(pkg_path, "r:gz")
    except (tarfile.TarError, OSError) as e:
        raise PackageError("升级包不是有效的 tar.gz：%s" % e)
    with tf:
        try:
            members = tf.getmembers()
        except tarfile.TarError as e:
            raise PackageError("升级包目录损坏：%s" % e)
        if not members or len(members) > MAX_MEMBERS:
            raise PackageError("升级包为空或条目过多（上限 %d）" % MAX_MEMBERS)
        total = 0
        manifest = None
        normalized = []
        for m in members:
            norm, parts = _normalize(m.name)
            if not (m.isfile() or m.isdir()):
                raise PackageError("升级包里不允许软链接/设备文件：%r" % m.name)
            if len(parts) == 1 and parts[0] == "manifest.json":
                if not m.isfile():
                    raise PackageError("manifest.json 必须是文件")
                manifest = _read_manifest(tf, m)
            total += m.size if m.isfile() else 0
            if total > MAX_EXTRACT_BYTES:
                raise PackageError("升级包解压后超过 %d MB" % (MAX_EXTRACT_BYTES // 1048576))
            normalized.append((m, norm))
        if manifest is None:
            raise PackageError("缺少 manifest.json，拒绝安装（请用发布程序打包）")
        if not any(n.startswith(("app/", "static/")) for _, n in normalized):
            raise PackageError("升级包里没有 app/ 或 static/ 代码")

        for m, norm in normalized:
            dest = os.path.join(staging, *norm.split("/"))
            if m.isdir():
                os.makedirs(dest, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            src = tf.extractfile(m)
            if src is None:
                raise PackageError("读取成员失败：%r" % m.name)
            try:
                with open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
            finally:
                src.close()

    py = _check_python(staging)
    return {
        "files": len([1 for m, _ in normalized if m.isfile()]),
        "bytes": total,
        "python_files": py,
        "manifest": manifest,
        "top": sorted(set(n.split("/")[0] for _, n in normalized)),
    }


def _check_python(staging):
    """替换前先编译一遍 .py，语法错的包直接拒掉，避免把面板搞成起不来。"""
    app_dir = os.path.join(staging, "app")
    count = 0
    if not os.path.isdir(app_dir):
        return 0
    for root, _dirs, files in os.walk(app_dir):
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(root, name)
            with open(path, "rb") as f:
                source = f.read()
            try:
                compile(source, path, "exec")
            except SyntaxError as e:
                raise PackageError("Python 语法错误 %s 第 %s 行：%s"
                                   % (os.path.relpath(path, staging), e.lineno, e.msg))
            count += 1
    return count
