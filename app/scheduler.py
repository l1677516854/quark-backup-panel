# -*- coding: utf-8 -*-
"""调度服务：定时备份 + 每日夸克登录态健康检查 + 漏跑补偿 + 自检诊断"""
import os
import threading
import time

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from . import notify, openlist_client, sync_engine, timeutil
from .db import (add_schedule_event, cfg_get, cfg_set, list_schedule_events,
                 today_scheduled_runs)

_BACKUP_JOB = "backup"
_HEALTH_JOB = "cookie_health"
_TZ = timeutil.scheduler_timezone()

try:
    _sched = BackgroundScheduler(timezone=_TZ)
except Exception:
    # 极老环境的 APScheduler 可能不接受固定 tzinfo 对象；退回等价的 UTC+8
    from datetime import timedelta, timezone
    _sched = BackgroundScheduler(timezone=timezone(timedelta(hours=8)))

_catch_up_timer = None


def _ensure_health():
    """校验登录态；失效时用已保存的凭证重写挂载（套件重启/挂载被清空的情况）"""
    try:
        openlist_client.check_cookie_health()
        return True, ""
    except Exception as e1:
        try:
            openlist_client.apply_saved_credential()
            return True, ""
        except Exception as e2:
            return False, "列目录失败（%s）；自动重挂失败（%s）" % (
                str(e1)[:150], str(e2)[:150])


def _skip(reason, level="error"):
    """跳过的理由既要发通知，也要落库——通知坏了的时候面板上仍然能查。"""
    add_schedule_event("tick", "skipped", reason)
    notify.broadcast("定时任务未执行", [reason], level)


def _backup_tick():
    """定时触发：先验证登录态，再按配置的同步模式启动"""
    if sync_engine.get_progress()["running"]:
        _skip("上一次备份仍在运行，本次跳过，避免并发写同一目录。", "warning")
        return
    if not openlist_client.has_credential():
        _skip("尚未登录夸克账号，请在管理面板「备份设置」中点「扫码登录夸克」。", "error")
        return
    ok, reason = _ensure_health()
    if not ok:
        cfg_set("cookie_status", "invalid")
        add_schedule_event("tick", "skipped", "夸克登录态失效：" + reason)
        notify.notify_cookie_alert(reason)
        notify.broadcast("定时任务未执行",
                         ["夸克登录态失效，本次备份已跳过。%s" % reason[:200]], "error")
        return
    cfg_set("cookie_status", "ok")
    mode = cfg_get("sync_mode", "incremental")
    try:
        started = sync_engine.start_run(mode=mode, trigger_type="scheduled")
    except ValueError as e:
        _skip("备份目标未就绪，本次跳过：%s" % e, "error")
        return
    if started:
        add_schedule_event("tick", "started", "mode=%s" % mode)
    else:
        _skip("已有任务在运行，本次跳过。", "warning")


def _health_tick():
    """每天固定时间检查夸克凭证，失效时自动重挂；仍失败则提前告警"""
    if not openlist_client.has_credential():
        return
    ok, reason = _ensure_health()
    if ok:
        cfg_set("cookie_status", "ok")
        cfg_set("cookie_alert_date", "")
        return
    cfg_set("cookie_status", "invalid")
    today = timeutil.today()
    if cfg_get("cookie_alert_date", "") != today:
        add_schedule_event("health", "failed", reason)
        notify.notify_cookie_alert(reason)
        cfg_set("cookie_alert_date", today)


def _schedule_parts():
    """返回 (hour, minute, kind, weekdays)，时间一律按北京时间解释。"""
    raw = cfg_get("schedule_time", "05:00")
    try:
        parts = raw.split(":")
        hour, minute = int(parts[0]), int(parts[1])
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError
    except (ValueError, IndexError):
        hour, minute = 5, 0
    days = [d.strip() for d in
            cfg_get("schedule_weekdays", "mon,tue,wed,thu,fri,sat,sun").split(",")
            if d.strip()]
    return hour, minute, cfg_get("schedule_kind", "daily"), days


def _scheduled_today_due():
    """今天设定的时刻是否已过、且今天属于应选星期。"""
    hour, minute, kind, days = _schedule_parts()
    n = timeutil.now()
    if (n.hour, n.minute) < (hour, minute):
        return False
    if kind == "weekly" and days:
        wd = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[n.weekday()]
        if wd not in days:
            return False
    return True


def _catch_up_check():
    """面板启动后补跑今天错过的那一次。

    只在全部条件满足时补：补跑开关开、定时启用、今天时刻已过、
    今天没有任何定时运行记录、当前没任务在跑。同一天只补一次，
    因为补跑本身会写 runs 表，下次启动再查时 runs>0 就跳过了。
    """
    try:
        if cfg_get("catch_up_enabled", "1") != "1":
            return
        if cfg_get("schedule_enabled", "1") != "1" or not _scheduled_today_due():
            return
        if today_scheduled_runs() > 0:
            return
        if sync_engine.get_progress()["running"]:
            return
        add_schedule_event("catch_up", "checking",
                           "今天 %s 已过但没有定时运行记录，准备补跑一次" %
                           cfg_get("schedule_time", "05:00"))
        _backup_tick()
    except Exception as e:
        add_schedule_event("catch_up", "error", str(e))


def reload():
    """配置保存后重建定时任务，返回下次运行时间字符串"""
    hour, minute, kind, days = _schedule_parts()
    if _sched.get_job(_BACKUP_JOB):
        _sched.remove_job(_BACKUP_JOB)
    if cfg_get("schedule_enabled", "1") == "1":
        kwargs = {"hour": hour, "minute": minute, "timezone": _TZ}
        if kind == "weekly":
            kwargs["day_of_week"] = ",".join(days) if days else "mon,tue,wed,thu,fri,sat,sun"
        _sched.add_job(_backup_tick, CronTrigger(**kwargs), id=_BACKUP_JOB,
                       replace_existing=True, max_instances=1, coalesce=True,
                       misfire_grace_time=3600)
    if not _sched.get_job(_HEALTH_JOB):
        _sched.add_job(_health_tick, CronTrigger(hour=4, minute=45, timezone=_TZ),
                       id=_HEALTH_JOB, replace_existing=True, max_instances=1)
    return next_run_time()


def start():
    global _catch_up_timer
    if not _sched.running:
        _sched.start()
    reload()
    if _catch_up_timer is None:
        # 面板刚起来时 OpenList / 挂载可能还没就绪，晚一点再补。
        _catch_up_timer = threading.Timer(60.0, _catch_up_check)
        _catch_up_timer.daemon = True
        _catch_up_timer.start()


def shutdown():
    global _catch_up_timer
    if _catch_up_timer is not None:
        _catch_up_timer.cancel()
        _catch_up_timer = None
    if _sched.running:
        _sched.shutdown(wait=False)


def _job_next_run(job):
    """兼容不同 APScheduler 版本：调度器未 start 时 Job 可能还没有next_run_time。"""
    if job is None:
        return None
    return getattr(job, "next_run_time", None) or getattr(job, "_next_run_time", None)


def next_run_time():
    nxt = _job_next_run(_sched.get_job(_BACKUP_JOB))
    # nxt 已带 _TZ（北京时区），直接格式化就是北京时间
    return nxt.strftime("%Y-%m-%d %H:%M:%S") if nxt else ""


def jobs_info():
    out = []
    for j in _sched.get_jobs():
        nxt = _job_next_run(j)
        out.append({"id": j.id,
                    "next_run_time": nxt.strftime("%Y-%m-%d %H:%M:%S") if nxt else ""})
    return out


def diagnose():
    """「定时没执行」的自检数据：下次运行、时区、今天是否已过、最近跳过原因。"""
    hour, minute, kind, days = _schedule_parts()
    job = _sched.get_job(_BACKUP_JOB)
    n = timeutil.now()
    due = _scheduled_today_due()
    runs_today = today_scheduled_runs()
    events = list_schedule_events(10)
    notes = []
    if cfg_get("schedule_enabled", "1") != "1":
        notes.append("定时备份开关是关的：到「备份设置 → 4. 执行时间」勾上「启用定时备份」后保存。")
    if not _sched.running:
        notes.append("调度器未运行：面板进程可能刚启动或异常，先刷新页面看是否恢复。")
    elif not job:
        notes.append("调度器里没有备份任务：保存一次备份设置即可重建。")
    if kind == "weekly" and days:
        wd = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[n.weekday()]
        if wd not in days:
            notes.append("今天是周%s，不在你设置的每周执行日里。" % wd)
    if due and runs_today == 0:
        notes.append("今天设定的 %02d:%02d 已过，但没有任何定时运行记录。"
                     "如果那个时间点 NAS 没开机或套件被停用，补跑开关会在面板启动 1 分钟后处理一次；"
                     "急着要结果就直接点「立即备份」。" % (hour, minute))
    elif runs_today > 0:
        notes.append("今天已有 %d 次定时运行记录。" % runs_today)
    skipped = [e for e in events if e.get("outcome") == "skipped"]
    if skipped:
        notes.append("最近一次跳过（%s）：%s" %
                     (skipped[0]["at"], skipped[0]["reason"]))
    if not notes:
        notes.append("调度状态正常，下次运行 %s。" % (next_run_time() or "（未排期）"))
    return {
        "scheduler_running": _sched.running,
        "timezone": timeutil.TZ_NAME,
        "now_beijing": timeutil.now_text(),
        "now_system_local": time.strftime("%Y-%m-%d %H:%M:%S"),
        "system_tz": os.environ.get("TZ") or "(未设置)",
        "schedule_enabled": cfg_get("schedule_enabled", "1") == "1",
        "catch_up_enabled": cfg_get("catch_up_enabled", "1") == "1",
        "schedule_kind": kind,
        "schedule_time": cfg_get("schedule_time", "05:00"),
        "schedule_weekdays": ",".join(days),
        "next_run_time": next_run_time(),
        "jobs": jobs_info(),
        "today_scheduled_runs": runs_today,
        "today_due": due,
        "recent_events": events,
        "notes": notes,
    }
