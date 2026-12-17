# -*- coding: utf-8 -*-
"""远程升级编排：备份 → 原子替换 → 记录 → 重启；以及回滚。

只替换 BASE_DIR（面板代码目录）下的 app/、static/、requirements-native.txt，
数据、日志、配置、二进制、vendor 一律不动。
"""
import datetime
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import time as _time

from .. import __version__, config, upgrade_config
from . import upgrade_package

CODE_DIR = config.CODE_DIR
BACKUP_DIR = os.path.join(config.DATA_DIR, "upgrade-backups")
INCOMING_DIR = os.path.join(config.DATA_DIR, "upgrade-incoming")
REPLACE_TOPS = ("app", "static", "requirements-native.txt")
KEEP_BACKUPS = 5


class UpgradeError(Exception):
    pass


def _stamp():
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


def _cleanup(path):
    try:
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        elif os.path.exists(path):
            os.remove(path)
    except BaseException:
        # 某些受管运行环境会拦截批量删除并抛 SystemExit；清不掉也不该让升级失败。
        pass


def _overlay(src, dst):
    """目录 rename 不可用时的兜底：把新代码逐文件覆盖到目标目录。"""
    if os.path.isdir(src):
        os.makedirs(dst, exist_ok=True)
        for name in os.listdir(src):
            _overlay(os.path.join(src, name), os.path.join(dst, name))
    else:
        parent = os.path.dirname(dst)
        if parent:
            os.makedirs(parent, exist_ok=True)
        shutil.copy2(src, dst)


def _swap(source_dir, top, tag):
    """把 source_dir/top 换到代码目录：先在同目录备好新副本，再两次 rename 原子切换。"""
    src = os.path.join(source_dir, top)
    if not os.path.exists(src):
        return False
    dst = os.path.join(CODE_DIR, top)
    tmp = dst + ".new-" + tag
    old = dst + ".old-" + tag
    _cleanup(tmp)
    _cleanup(old)
    if os.path.isdir(src):
        shutil.copytree(src, tmp)
    else:
        shutil.copy2(src, tmp)
    had = os.path.exists(dst)
    if had:
        try:
            os.rename(dst, old)
        except OSError:
            old = ""   # 旧目录被占用、移不走时，后面走逐文件覆盖
    try:
        os.rename(tmp, dst)
    except OSError as e:
        upgrade_config.log("目录 rename 不可用，改用逐文件覆盖：%s" % e)
        _overlay(tmp, dst)
        _cleanup(tmp)
    if old:
        _cleanup(old)
    return True


def _backup(action):
    os.makedirs(BACKUP_DIR, exist_ok=True)
    os.makedirs(CODE_DIR, exist_ok=True)
    bid = _stamp()
    dest = os.path.join(BACKUP_DIR, bid)
    os.makedirs(dest)
    for top in REPLACE_TOPS:
        src = os.path.join(CODE_DIR, top)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(dest, top))
        elif os.path.isfile(src):
            shutil.copy2(src, os.path.join(dest, top))
    with open(os.path.join(dest, "backup.json"), "w", encoding="utf-8") as f:
        json.dump({"id": bid, "time": upgrade_config.now(), "action": action,
                   "version": __version__}, f, ensure_ascii=False, indent=2)
    _prune()
    return bid


def _prune():
    ids = sorted([d for d in os.listdir(BACKUP_DIR)
                  if os.path.isdir(os.path.join(BACKUP_DIR, d))], reverse=True)
    for name in ids[KEEP_BACKUPS:]:
        _cleanup(os.path.join(BACKUP_DIR, name))


def backups():
    if not os.path.isdir(BACKUP_DIR):
        return []
    rows = []
    for name in sorted(os.listdir(BACKUP_DIR), reverse=True):
        path = os.path.join(BACKUP_DIR, name)
        if not os.path.isdir(path):
            continue
        meta = {}
        try:
            with open(os.path.join(path, "backup.json"), "r", encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            pass
        rows.append({"id": name, "time": meta.get("time", ""),
                     "action": meta.get("action", ""), "version": meta.get("version", "")})
    return rows


def _restore(bid, tag):
    source = os.path.join(BACKUP_DIR, bid)
    if not os.path.isdir(source):
        raise UpgradeError("找不到备份 %s" % bid)
    for top in REPLACE_TOPS:
        if os.path.exists(os.path.join(source, top)):
            _swap(source, top, tag)
        else:
            # 升级前用的是安装目录里的原版代码：删掉覆盖层即回退到原版。
            _cleanup(os.path.join(CODE_DIR, top))


def _self_environ():
    """读取本进程启动时的完整环境变量（Linux /proc/self/environ）。

    runtime.sh 通过 start-stop-status 拉起 uvicorn 时设置了一整套环境变量
    （CODE_DIR / DATA_DIR / PYTHONPATH / BACKUP_ROOT / OPENLIST_* / RCLONE_BIN /
    PANEL_PORT / UPGRADE_RUNTIME）。自重启复用这些值，就不依赖任何外部脚本，
    也不受 DSM 是否注入 SYNOPKG_PKGDEST 影响。
    """
    try:
        with open("/proc/self/environ", "rb") as f:
            raw = f.read()
        env = {}
        for item in raw.split(b"\x00"):
            if b"=" in item:
                k, v = item.split(b"=", 1)
                env[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
        return env
    except Exception:
        return dict(os.environ)


def _restart_log(line):
    try:
        with open(os.path.join(config.LOG_DIR, "restart.log"), "ab") as f:
            f.write(("%s %s\n" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                  line)).encode("utf-8"))
    except Exception:
        pass


def restart_panel():
    """自重启面板进程：原地 os.execv 替换，PID 不变。

    三代实现的教训：
    1) 最早调用 runtime.sh restart-panel —— DSM 不注入 SYNOPKG_PKGDEST，
       拿不到 PID，杀不掉旧 uvicorn，升级文件落盘但进程始终跑旧代码；
    2) 后来改成 /bin/sh -c 'pkill -f <rclone完整路径>; kill 旧PID; 起新进程'
       —— 这段脚本本身由 sh -c 承载，命令行里含同样的 rclone 路径字符串，
       pkill -f 把脚本自己匹配上了，脚本当场自杀，kill 和启动新进程都没执行。
       表现是「接口返回重启成功、版本永远不变、面板从不断开」；
    3) 真正的病根：能执行重启的是**内存里正在运行的那一份代码**。
       一旦这份代码本身有缺陷，磁盘上新版本写得再对也永远加载不上（引导死锁），
       每次都要人工去套件中心停用→启用。

    现在改用 os.execv 原地替换：不杀进程、不抢端口、不依赖 shell 和 pkill，
    PID 保持不变，DSM 的进程记录也不会失效；失败会在 restart.log 留痕。
    唯一的前置动作是清掉残留 rclone（用 pkill -x，只按可执行文件名精确匹配，
    不会误伤 sh 或面板自身）。
    """
    import sys
    import threading
    if os.name == "nt":
        return False, "本机开发模式不自动重启，请手工重启面板后新代码生效"

    env = _self_environ()
    py = sys.executable or env.get("PYTHON", "") or "/usr/bin/python3"
    code_dir = env.get("CODE_DIR") or CODE_DIR
    port = str(env.get("PANEL_PORT") or config.PANEL_PORT)
    wd = env.get("DATA_DIR") or config.DATA_DIR
    argv = [py, "-m", "uvicorn", "--app-dir", code_dir,
            "app.main:app", "--host", "0.0.0.0", "--port", port]

    def _exec():
        # 留出时间把 HTTP 响应发回给调用方，否则发布端只会看到连接被重置。
        _time.sleep(1.5)
        try:
            subprocess.run(["pkill", "-x", "rclone"], timeout=5,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
        try:
            os.chdir(wd)
        except Exception:
            pass
        os.environ["CODE_DIR"] = code_dir
        os.environ["PANEL_PORT"] = port
        os.environ["PYTHONPATH"] = env.get("PYTHONPATH", code_dir)
        os.environ["DATA_DIR"] = wd
        _restart_log("[restart] execv pid=%d from=%s -> exec %s"
                     % (os.getpid(), __version__, " ".join(argv)))
        try:
            os.execv(py, argv)
        except Exception as e:
            # execv 失败时进程还活着，面板继续以旧代码服务，至少不会失联。
            _restart_log("[restart] execv FAILED: %r" % (e,))

    try:
        threading.Thread(target=_exec, daemon=True).start()
        return True, "已在后台原地重启面板（进程 PID 不变），约 3 秒后新代码生效"
    except Exception as e:
        return False, "触发自重启失败，请手工重启：%s" % e


def info():
    return {
        "version": __version__,
        "code_dir": CODE_DIR,
        # _swap 要在 CODE_DIR 下创建/重命名目录，看的是它父目录的写权限。
        "code_writable": os.access(os.path.dirname(CODE_DIR), os.W_OK),
        "runtime_script": config.UPGRADE_RUNTIME,
        "runtime_available": os.path.isfile(config.UPGRADE_RUNTIME),
        "max_package_mb": config.UPGRADE_MAX_BYTES // 1048576,
        "token": upgrade_config.token_info(),
        "last": upgrade_config.last(),
        "history": upgrade_config.history(),
        "backups": backups(),
    }


def apply(pkg_path, note="", client="", auto_restart=True):
    """安装一个已落地的升级包。成功返回摘要，失败抛 UpgradeError（内部已尽力回滚）。"""
    os.makedirs(INCOMING_DIR, exist_ok=True)
    staging = tempfile.mkdtemp(prefix="upg-stage-", dir=config.DATA_DIR)
    tag = _stamp()
    try:
        summary = upgrade_package.unpack(pkg_path, staging)
        bid = _backup("upgrade")
        try:
            swapped = [t for t in REPLACE_TOPS if _swap(staging, t, tag)]
            if not swapped:
                raise UpgradeError("升级包里没有可替换的代码")
        except Exception as e:
            upgrade_config.log("替换失败，尝试自动回滚：%s" % e)
            try:
                _restore(bid, tag)
            except Exception as re:
                upgrade_config.log("自动回滚失败，请用备份目录手工恢复：%s" % re)
            raise UpgradeError("升级失败，已尝试回滚：%s" % e)
        entry = upgrade_config.add_history({
            "action": "apply", "result": "成功", "backup_id": bid,
            "note": note, "client": client, "files": summary["files"],
            "bytes": summary["bytes"], "version": summary["manifest"].get("version", ""),
            "tops": ",".join(swapped),
        })
        restarted, msg = False, "已按发布设置跳过自动重启"
        if auto_restart:
            restarted, msg = restart_panel()
        upgrade_config.log("apply 完成 files=%s bytes=%s backup=%s restart=%s"
                           % (summary["files"], summary["bytes"], bid, restarted))
        return {"ok": True, "backup_id": bid, "history": entry,
                "files": summary["files"], "bytes": summary["bytes"],
                "python_files": summary["python_files"], "tops": swapped,
                "restarted": restarted, "restart_message": msg}
    finally:
        try:
            shutil.rmtree(staging, ignore_errors=True)
        except BaseException:
            pass
        _cleanup(pkg_path)


def rollback(backup_id="", client=""):
    rows = backups()
    bid = backup_id or (rows[0]["id"] if rows else "")
    if not bid:
        raise UpgradeError("没有可用的备份，无法回滚")
    if bid not in [r["id"] for r in rows]:
        raise UpgradeError("备份不存在：%s" % bid)
    tag = _stamp()
    _restore(bid, tag)
    entry = upgrade_config.add_history({
        "action": "rollback", "result": "成功", "backup_id": bid, "client": client,
    })
    restarted, msg = restart_panel()
    upgrade_config.log("rollback 完成 backup=%s restart=%s" % (bid, restarted))
    return {"ok": True, "backup_id": bid, "history": entry,
            "restarted": restarted, "restart_message": msg}
