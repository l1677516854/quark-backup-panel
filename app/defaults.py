# -*- coding: utf-8 -*-
"""配置项定义、默认值与校验"""
import re

DEFAULTS = {
    # 扫码登录主通道（QuarkTV：refresh_token + 签名用的 device_id）
    "quark_refresh_token": "",
    "quark_device_id": "",
    # 手动粘贴兜底通道（Quark：网页版 Cookie）
    "quark_cookie": "",
    "cookie_status": "unknown",
    "source_path": "/quark/u8bak",
    "target_rel": "",
    "sync_mode": "incremental",
    "schedule_enabled": "1",
    "schedule_kind": "daily",
    "schedule_time": "05:00",
    "schedule_weekdays": "mon,tue,wed,thu,fri,sat,sun",
    # 面板进程启动时若发现「今天配置的时刻已过且今天没跑过」，补跑一次（见 scheduler.py）
    "catch_up_enabled": "1",
    "verify_after_run": "1",
    # 并发档位。夸克 CDN 对单条连接限速很狠（实测单条约 4~5 MB/s），
    # 会员带宽要靠多条连接才跑得满，所以这两个值直接决定总速度。
    # transfers=同时传几个文件，streams=每个文件分几段并发。
    # 总连接数 ≈ transfers × streams，8×8=64 条已是常见上限，再高收益递减。
    "transfers": "4",
    "streams": "6",
    "io_timeout": "10m",
    "notify_enabled": "1",
    "notify_on_success": "1",
    "notify_on_failure": "1",
    # 飞书/钉钉自定义机器人的「安全设置 → 自定义关键词」。
    # 面板会把这个词自动加在每条消息开头，否则飞书返回 19024 Key Words Not Found。
    "notify_keyword": "backup",
    "feishu_webhook": "",
    "feishu_secret": "",
    "dingtalk_webhook": "",
    "dingtalk_secret": "",
}

# 内部凭证：只允许扫码流程写入，不允许通过 /api/config 提交覆盖
INTERNAL_KEYS = {"quark_refresh_token", "quark_device_id"}

# 页面上可编辑的配置项
EDITABLE_KEYS = [k for k in DEFAULTS if k not in INTERNAL_KEYS]

# 回显时脱敏的项（返回掩码，保存时填掩码表示不修改）
SENSITIVE_KEYS = {"quark_cookie", "quark_refresh_token", "feishu_webhook",
                  "feishu_secret", "dingtalk_webhook", "dingtalk_secret"}

SYNC_MODES = {"incremental", "full", "compare", "mirror", "recent"}
WEEKDAYS = {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}
MASK_PREFIX = "******"


def mask(value):
    if not value:
        return ""
    tail = value[-4:] if len(value) > 8 else ""
    return "%s%s" % (MASK_PREFIX, tail)


def validate(key, value):
    """返回 (ok, 错误信息或规范化后的值)"""
    value = str(value).strip()
    if key not in DEFAULTS:
        return False, "未知配置项 %s" % key
    if key == "sync_mode" and value not in SYNC_MODES:
        return False, "同步模式取值非法"
    if key == "schedule_time":
        try:
            p = value.split(":")
            h, m = int(p[0]), int(p[1])
            if not (0 <= h <= 23 and 0 <= m <= 59):
                raise ValueError
            value = "%02d:%02d" % (h, m)
        except (ValueError, IndexError):
            return False, "时间格式应为 HH:MM"
    if key == "schedule_kind" and value not in ("daily", "weekly"):
        return False, "调度类型取值非法"
    if key == "schedule_weekdays":
        days = [d.strip() for d in value.split(",") if d.strip()]
        if days and not set(days).issubset(WEEKDAYS):
            return False, "星期取值非法"
    if key in ("schedule_enabled", "catch_up_enabled", "verify_after_run",
               "notify_enabled", "notify_on_success", "notify_on_failure"):
        value = "1" if value in ("1", "true", "on", "True") else "0"
    if key == "notify_keyword":
        # 关键词是消息正文的一部分，不能塞进换行或控制字符，也不给超长值
        value = " ".join(value.split())
        if len(value) > 32:
            return False, "机器人关键词最长 32 个字符"
    if key == "target_rel":
        value = value.strip("/\\")
        if ".." in value or value.startswith(("/", "\\")):
            return False, "目标子目录不能包含 .. 或绝对路径"
    if key == "source_path":
        if not value.startswith("/"):
            return False, "网盘目录必须以 / 开头"
    if key in ("feishu_webhook", "dingtalk_webhook") and value and not value.startswith("http"):
        return False, "webhook 地址必须以 http 开头"
    if key in ("transfers", "streams"):
        try:
            n = int(value)
        except ValueError:
            return False, "请输入 1~16 之间的整数"
        if not 1 <= n <= 16:
            return False, "请输入 1~16 之间的整数"
        value = str(n)
    if key == "io_timeout":
        # rclone 单文件读超时：网络抖动时不至于一个文件卡死整批任务
        if not re.match(r"^\d+[smh]$", value):
            return False, "超时格式应为 10m / 60s / 1h 这类"
    return True, value
