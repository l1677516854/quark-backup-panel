# -*- coding: utf-8 -*-
"""NAS 目标目录浏览：列出挂载进容器的 NAS 目录树、支持选中与新建子文件夹

compose 把 NAS 共享文件夹的父目录整体 bind 到 config.BACKUP_ROOT（/nas），
所以这里能列出 NAS 上所有共享文件夹，用户可选任意一个或它的子目录作为备份目标。
只暴露挂载根内部的目录，不列文件内容、不允许越界或写文件。
"""
import getpass
import os
import re

from fastapi import APIRouter, Body, HTTPException, Query

from .. import config
from ..auth import require_login

router = APIRouter(prefix="/nas", tags=["NAS 目录"])

# 文件夹名：不含路径分隔符和 Windows 保留字符，长度 1~64
_NAME_RE = re.compile(r"^[^/\\:*?\"<>|\x00-\x1f]{1,64}$")

# 群晖/DSM 系统目录，列出来会干扰选择，也不该作为备份目标
_HIDDEN_NAMES = {"#recycle", "#snapshot", "lost+found", "@eaDir"}


def _hidden(name):
    return name.startswith(("@", ".")) or name in _HIDDEN_NAMES


def _process_user():
    """当前套件进程的账号名。DSM 7 第三方套件是系统内部用户，授权时要按这个名字找。"""
    try:
        import pwd
        return pwd.getpwuid(os.geteuid()).pw_name
    except Exception:
        return getpass.getuser()


def _perm_hint(name):
    """把裸的 Errno 13 换成可以照着做的 DSM 授权步骤。

    本部署按最小授权：写入权限只给配置里的备份目标子目录，共享文件夹这一层
    和中间上级目录只给「遍历/列出」，其他共享一律不授权。
    注意不能把报错的共享名当成目标目录，否则会误导用户给整个共享开读写。
    """
    from ..db import cfg_get
    user = _process_user()
    target = (cfg_get("target_rel", "") or "").replace("\\", "/").strip("/")
    parts = [p for p in target.split("/") if p]
    share = parts[0] if parts else name
    if target:
        goal = ("当前配置的备份目标是「%s」，只有最后这一层（%s）给 %s 勾「读取/写入」。"
                % (target, parts[-1], user))
        last = parts[-1]
    else:
        goal = ("尚未设置 NAS 目标子目录：先到「备份设置」把目标填成 "
                "「backup/数据库备份」并保存，再按下面授权。")
        last = "数据库备份"
    return (
        "没有权限读取 NAS 目录「%s」：面板以系统内部用户 %s 运行，"
        "该账号还没被授权访问这个路径。%s"
        "共享文件夹「%s」以及中间每一层上级目录，都只给「遍历文件夹 / 列出文件夹」，"
        "不给写入；其他共享文件夹一律不用授权。"
        "操作：① 控制面板 → 共享文件夹 → 选中「%s」→ 编辑 → 权限 → "
        "切到「系统内部用户」→ 找到 %s → 只勾「遍历 / 列出」→ 确定；"
        "② File Station → 找到「%s」这一层 → 属性 → 权限 → "
        "给 %s 勾「读取/写入」→ 确定；"
        "③ 回面板点「↻ 刷新」。上级列不出来是正常的，用「直接输入路径」"
        "直接进目标目录即可，不必给共享开读写。"
        % (name, user, goal, share, share, user, last, user))


def _display(root, rel):
    """按挂载根的写法展示：Linux /nas/测试/...，UNC 与 Windows 本地路径用反斜杠"""
    sep = "\\" if ("\\" in root and "/" not in root) else "/"
    return root.rstrip("/\\") + (sep + rel.replace("/", sep) if rel else "")


def _safe_path(rel):
    """把相对路径解析到 BACKUP_ROOT 内，返回 (root, full, rel)。

    拦截绝对路径、.. 、盘符写法以及指向根目录之外的符号链接。
    """
    rel = (rel or "").strip().replace("\\", "/")
    parts = [p for p in rel.split("/") if p and p != "."]
    if rel.startswith("/") or ".." in parts or ":" in rel or "\x00" in rel:
        raise HTTPException(400, "目录路径非法")
    root = os.path.realpath(config.BACKUP_ROOT)
    full = os.path.realpath(os.path.join(root, *parts)) if parts else root
    if full != root and not full.startswith(root + os.sep):
        raise HTTPException(400, "目录超出 NAS 挂载根")
    return root, full, "/".join(parts)


@router.get("/dirs")
def list_dirs(path: str = Query(default=""), _: int = require_login):
    root, full, rel = _safe_path(path)
    if not os.path.isdir(full):
        raise HTTPException(
            404, "目录不存在：%s。若这是挂载根，请检查 compose 的 NAS_ROOT_PATH 是否正确"
                 "（当前 %s）" % (rel or "NAS 挂载根", config.BACKUP_ROOT))
    try:
        names = os.listdir(full)
    except PermissionError:
        raise HTTPException(403, _perm_hint(os.path.basename(full) or "NAS 挂载根"))
    except OSError as e:
        raise HTTPException(502, "读取 NAS 目录失败：%s" % e)
    dirs = []
    files = 0
    hidden = 0
    denied = 0
    for name in sorted(names):
        p = os.path.join(full, name)
        # 不跟随软链接，避免把挂载根外的目录带进树里
        if os.path.isdir(p) and not os.path.islink(p):
            if _hidden(name):
                hidden += 1
                continue
            readable = os.access(p, os.R_OK | os.X_OK)
            writable = os.access(p, os.W_OK)
            if not readable:
                denied += 1
            dirs.append({"name": name, "readable": readable, "writable": writable})
        elif os.path.isfile(p):
            files += 1
    return {
        "root": root,
        "path": rel,
        "display": _display(root, rel),
        "is_root": not rel,
        "dirs": dirs,
        "file_count": files,
        "hidden_count": hidden,
        "denied_count": denied,
        "process_user": _process_user(),
        "writable": os.access(full, os.W_OK),
    }


@router.get("/access")
def access(_: int = require_login):
    """权限自检：列出一级共享的可读/可写状态，直接指出要给哪个账号授权。"""
    from ..db import cfg_get
    root = os.path.realpath(config.BACKUP_ROOT)
    user = _process_user()
    target = (cfg_get("target_rel", "") or "").strip("/\\")
    result = {
        "process_user": user,
        "uid": os.geteuid() if hasattr(os, "geteuid") else -1,
        "root": root,
        "root_readable": os.access(root, os.R_OK | os.X_OK),
        "target_rel": target,
        "shares": [],
        "hint": ("最小授权：共享文件夹「%s」只给 %s 勾「遍历 / 列出」，不给写入；"
                 "只有目标子目录「%s」在 File Station 里给 %s 勾「读取/写入」；"
                 "其他共享一律不授权。上级列不出来时用目录选择器的"
                 "「直接输入路径」直接进目标目录。" %
                 (target.split("/")[0] if target else "（目标所在共享）", user,
                  target or "（尚未设置）", user)),
    }
    if target and ".." not in target.split("/") and ":" not in target:
        p = os.path.realpath(os.path.join(root, *target.split("/")))
        if p == root or p.startswith(root + os.sep):
            result["target_dir"] = p
            result["target_readable"] = os.access(p, os.R_OK | os.X_OK)
            result["target_writable"] = os.access(p, os.W_OK)
    try:
        names = os.listdir(root)
    except OSError as e:
        result["error"] = "读取挂载根失败：%s" % e
        return result
    for name in sorted(names):
        p = os.path.join(root, name)
        if os.path.isdir(p) and not os.path.islink(p) and not _hidden(name):
            result["shares"].append({
                "name": name,
                "readable": os.access(p, os.R_OK | os.X_OK),
                "writable": os.access(p, os.W_OK),
            })
    return result


@router.post("/mkdir")
def mkdir(payload: dict = Body(...), _: int = require_login):
    rel = str(payload.get("path", ""))
    name = str(payload.get("name", "")).strip()
    if not _NAME_RE.match(name) or name in (".", "..") or _hidden(name):
        raise HTTPException(400, "文件夹名称非法：不能含 / \\ : * ? \" < > |，长度 1~64")
    root, full, cur = _safe_path(rel)
    if not os.path.isdir(full):
        raise HTTPException(404, "上级目录不存在")
    if not os.access(full, os.W_OK):
        raise HTTPException(403, _perm_hint(os.path.basename(full) or "NAS 挂载根"))
    target = os.path.join(full, name)
    if os.path.lexists(target):
        raise HTTPException(400, "同名文件夹已存在")
    try:
        os.mkdir(target)
    except PermissionError:
        raise HTTPException(403, _perm_hint(os.path.basename(full) or "NAS 挂载根"))
    except OSError as e:
        raise HTTPException(502, "创建失败：%s" % e)
    new_rel = (cur + "/" if cur else "") + name
    return {"ok": True, "path": new_rel, "display": _display(root, new_rel)}
