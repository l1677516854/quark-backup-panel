# -*- coding: utf-8 -*-
"""系统状态：连接、磁盘、调度、依赖"""
import os
import shutil

from fastapi import APIRouter

from .. import __version__, config, openlist_client, scheduler, sync_engine, timeutil
from ..auth import require_login
from ..db import cfg_get, get_db, list_schedule_events, today_scheduled_runs

router = APIRouter(tags=["系统"])


@router.get("/health")
def health():
    """容器健康检查，无需登录"""
    return {"ok": True, "version": __version__}


def _disk(path):
    try:
        usage = shutil.disk_usage(path)
        return {"total": usage.total, "used": usage.used, "free": usage.free,
                "percent": round(usage.used / usage.total * 100, 1) if usage.total else 0}
    except Exception as e:
        return {"error": str(e)[:200]}


def _openlist_reachable():
    return openlist_client.ping()


def _rclone_available():
    """容器版 rclone 在 PATH 里；原生 .spk 版是套件内的绝对路径二进制。"""
    b = config.RCLONE_BIN
    if os.sep in b or (os.altsep and os.altsep in b):
        return os.path.isfile(b) and os.access(b, os.X_OK)
    return shutil.which(b) is not None


def _target_info():
    """权限自检以「实际备份目标目录」为准，不是以 /volume1 根为准。

    按最小授权只给目标子目录读写时，挂载根本来就是不可写的，
    拿根来判断会误报失败。
    """
    rel = (cfg_get("target_rel", "") or "").strip("/\\")
    root = config.BACKUP_ROOT
    p = root
    if rel and ".." not in rel.split("/") and ":" not in rel:
        p = os.path.join(root, *rel.split("/"))
    exists = os.path.isdir(p)
    writable = exists and os.access(p, os.W_OK)
    if not rel:
        hint = "还没设置 NAS 目标子目录：到「备份设置」里选一个目录再保存"
    elif not exists:
        hint = "目标目录不存在：%s（检查目录名与 DSM 授权）" % p
    elif not writable:
        hint = "目标目录不可写：%s（只需给这一层勾读取/写入，上级给遍历即可）" % p
    else:
        hint = "%s · 已授权可写" % p
    return {"target_rel": rel, "target_dir": p, "target_exists": exists,
            "target_writable": writable, "target_hint": hint, "check_path": p}


@router.get("/system/status")
def status(_: int = require_login):
    with get_db() as conn:
        last = conn.execute(
            "SELECT id, status, finished_at, mode, files_new, files_failed "
            "FROM runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
    # 绝不在这里自动创建目录：/nas 是 bind mount，挂载失败时若建出容器内部空目录，
    # 备份会悄悄写进容器而不是 NAS，重启即丢。不存在就如实报出来。
    root_exists = os.path.isdir(config.BACKUP_ROOT)
    target = _target_info()
    return {
        "version": __version__,
        **target,
        "next_run_time": scheduler.next_run_time(),
        "now_beijing": timeutil.now_text(),
        "schedule_time": cfg_get("schedule_time", "05:00"),
        "schedule_kind": cfg_get("schedule_kind", "daily"),
        "catch_up_enabled": cfg_get("catch_up_enabled", "1") == "1",
        "today_scheduled_runs": today_scheduled_runs(),
        "last_schedule_event": (list_schedule_events(1) or [None])[0],
        "jobs": scheduler.jobs_info(),
        "running": sync_engine.get_progress()["running"],
        "last_run": dict(last) if last else None,
        "backup_root": config.BACKUP_ROOT,
        "backup_root_mounted": root_exists,
        "mount_hint": "" if root_exists else
                       "NAS 目标目录不存在：检查 NAS_ROOT_PATH / BACKUP_ROOT 设置，以及套件用户对共享文件夹的权限",
        "backup_root_writable": root_exists and os.access(config.BACKUP_ROOT, os.W_OK),
        "disk": _disk(target["check_path"] if target["target_exists"] else config.BACKUP_ROOT),
        "openlist_url": config.OPENLIST_URL,
        "openlist_reachable": _openlist_reachable(),
        "rclone_available": _rclone_available(),
        "cookie_status": cfg_get("cookie_status", "unknown"),
        "schedule_enabled": cfg_get("schedule_enabled", "1") == "1",
        "load": _load(),
    }


def _load():
    """NAS 的 CPU 负载 / 内存 / 并发数，用来判断「速度上不去」到底卡在哪。

    三者的含义完全不同：
      - 负载接近核数 → NAS 自己算不过来（rclone 校验、加密、磁盘队列），
        再加并发只会更慢，要减少 transfers/streams；
      - 负载很低但速度也低 → 卡在网络或对端限速，加并发才有意义；
      - 内存吃紧 → 并发开太大，每个分段都要缓冲。
    这些值只读，不会影响正在跑的任务。
    """
    out = {"cpus": os.cpu_count()}
    try:
        out["load1"], out["load5"], out["load15"] = [round(x, 2) for x in os.getloadavg()]
    except (OSError, AttributeError):
        pass
    try:
        info = {}
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                key, _, rest = line.partition(":")
                info[key] = int(rest.split()[0])
        total = info.get("MemTotal", 0)
        avail = info.get("MemAvailable", 0)
        if total:
            out["mem_total_mb"] = total // 1024
            out["mem_used_percent"] = round((total - avail) * 100.0 / total, 1)
    except (OSError, ValueError, IndexError):
        pass
    try:
        # rclone 当前有几个进程、是否还有上次重启遗留的孤儿进程。
        # 孤儿进程会静默抢带宽，表现为「加并发不提速」，所以要能看见。
        procs = []
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                with open("/proc/%s/comm" % pid, encoding="utf-8") as f:
                    if f.read().strip() != "rclone":
                        continue
                with open("/proc/%s/stat" % pid, encoding="utf-8") as f:
                    fields = f.read().split()
                # stat 第 3 列是状态：R/S 在跑、Z 僵尸、D 阻塞等 IO
                state = fields[2] if len(fields) > 2 else "?"
                cpu = 0.0
                if len(fields) > 15:
                    cpu = round((int(fields[13]) + int(fields[14])) / os.sysconf("SC_CLK_TCK"), 1)
                procs.append({"pid": int(pid), "state": state, "cpu_s": cpu})
            except (OSError, ValueError, IndexError):
                continue
        out["rclone_procs"] = len(procs)
        out["rclone_detail"] = procs
    except OSError:
        pass
    try:
        # 网卡协商速率：备份速度的上限往往就是它。1000 = 千兆（理论上限约 113 MB/s），
        # 2500 = 2.5G。如果实测已经贴近理论值，再加并发是白费力气，得换网口/交换机。
        nics = {}
        for name in os.listdir("/sys/class/net"):
            if name == "lo":
                continue
            try:
                with open("/sys/class/net/%s/speed" % name, encoding="utf-8") as f:
                    nics[name] = int(f.read().strip())
            except (OSError, ValueError):
                continue
        out["nics_mbps"] = nics
    except OSError:
        pass
    return out


@router.get("/system/scheduler")
def scheduler_diagnose(_: int = require_login):
    """「定时没执行」的自检：时区、下次运行、今天是否已过、最近跳过原因。"""
    return scheduler.diagnose()
