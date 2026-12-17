# -*- coding: utf-8 -*-
"""统一按北京时间 (UTC+8) 处理时间，不依赖 NAS 系统时区。

DSM 的系统时区常被设成 UTC 或跟随路由器。若直接用 time.strftime /
datetime.now()，定时任务的「今天 05:00」判断、通知里的时间戳都会差 8 小时，
表现就是「早上 5 点没执行」。这里统一用固定 UTC+8，避免 tzdata 缺失或
系统 TZ 不同带来的偏差。
"""
from datetime import datetime, timedelta, timezone

TZ_NAME = "Asia/Shanghai (UTC+8)"
_OFFSET = timedelta(hours=8)
_FIXED = timezone(_OFFSET)


def now():
    """当前北京时间（aware datetime）"""
    return datetime.now(_FIXED)


def now_text():
    return now().strftime("%Y-%m-%d %H:%M:%S")


def today():
    return now().strftime("%Y-%m-%d")


def hhmm():
    return now().strftime("%H:%M")


def scheduler_timezone():
    """给 APScheduler 的时区对象。

    优先用 IANA 时区（能正确处理历史夏令时，中国 1991 年后无夏令时），
    若套件环境的 tzdata / pytz 缺失则退回固定 UTC+8，
    绝不让调度器初始化失败导致面板起不来或任务根本没排上。
    """
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Asia/Shanghai")
    except Exception:
        pass
    try:
        import pytz
        return pytz.timezone("Asia/Shanghai")
    except Exception:
        pass
    return _FIXED


def tzinfo():
    """给 CronTrigger 用；与 scheduler_timezone 保持同一套回退逻辑。"""
    return scheduler_timezone()
