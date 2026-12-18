# -*- coding: utf-8 -*-
"""通知服务：飞书 / 钉钉自定义机器人单向推送。

说明：只向用户自己配置的群机器人 webhook 推送文本消息，
不调用任何业务 OpenAPI，不读写任何业务数据。
"""
import base64
import hashlib
import hmac
import time
import urllib.parse

import httpx

from . import timeutil
from .db import cfg_get

_TIMEOUT = httpx.Timeout(10.0)


def _on(kind, default="1"):
    return cfg_get(kind, default) == "1"


def _with_keyword(text):
    """飞书/钉钉自定义机器人开了「自定义关键词」校验时，正文必须包含那个词。

    用户把机器人安全设置里的关键词填到 notify_keyword，这里统一前置到第一行，
    这样测试消息、定时告警、备份结果都一定带词，不会再返回
    code 19024 / errcode 310000。留空表示不额外加词（用户已关闭该校验）。
    """
    kw = (cfg_get("notify_keyword", "备份") or "").strip()
    if not kw or kw in text:
        return text
    return "%s\n%s" % (kw, text)


def _friendly_error(channel, status, data):
    """把机器人返回的业务错误码翻译成能照着做的处理步骤。

    安全设置校验失败时 HTTP 仍是 200，只看状态码会误判成功，
    只把原始 JSON 丢给用户又看不懂（例如 19024 Key Words Not Found）。
    """
    raw = "HTTP %s %s" % (status, data)
    msg = str(data.get("msg") or data.get("errmsg") or data.get("message") or "")
    low = msg.lower()
    if channel == "feishu":
        code = str(data.get("code", ""))
        if code == "19024" or "key words not found" in low or "keyword" in low:
            kw = (cfg_get("notify_keyword", "备份") or "").strip() or "（未填）"
            return ("飞书机器人开启了「自定义关键词」校验，但消息里没命中关键词（%s）。"
                    "当前面板填的关键词是「%s」。"
                    "处理：① 飞书群 → 设置 → 群机器人 → 该机器人 → 安全设置，"
                    "看清里面设的关键词；② 把那个词原样填到面板"
                    "「通知设置 → 机器人关键词」并保存（面板会自动把它加在每条消息开头）；"
                    "③ 或把安全设置改成「签名校验」并在面板填「加签密钥」，"
                    "也可以直接关闭关键词校验。" % (raw, kw))
        if code == "19021" or "sign not match" in low or "签名" in msg:
            return ("飞书签名校验失败（%s）：机器人开了「签名校验」，"
                    "但面板没填或填错了加签密钥。处理：把机器人安全设置里的 secret "
                    "填到「通知设置 → 加签密钥」并保存；或关闭签名校验改用关键词。" % raw)
        if code in ("19001", "19002", "19003") or "ip" in low:
            return ("飞书机器人拒绝了请求（%s）：检查是不是还开了「IP 白名单」，"
                    "把 NAS 出口 IP 加进白名单，或改用签名校验。" % raw)
        return raw
    if "sign" in low or "签名" in msg:
        return ("钉钉签名校验失败（%s）：把机器人安全设置里的 secret 填到"
                "「通知设置 → 加签密钥」并保存；或关闭签名校验。" % raw)
    if str(data.get("errcode", "")) == "310000" or "keyword" in low or "关键词" in msg:
        return ("钉钉关键词校验未通过（%s）：把机器人安全设置里的「自定义关键词」"
                "原样填到面板「通知设置 → 机器人关键词」并保存，"
                "面板会自动把它加在每条消息开头。" % raw)
    return raw


def _feishu_url(webhook, secret):
    """飞书自定义机器人加签：key = timestamp + \\n + secret，对空串做 HMAC"""
    if not secret:
        return webhook
    ts = str(int(time.time()))
    string_to_sign = "%s\n%s" % (ts, secret)
    sign = base64.b64encode(
        hmac.new(string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
    ).decode("utf-8")
    sep = "&" if "?" in webhook else "?"
    return "%s%stimestamp=%s&sign=%s" % (webhook, sep, ts, urllib.parse.quote(sign))


def _dingtalk_url(webhook, secret):
    """钉钉自定义机器人加签：key = secret，msg = timestamp + \\n + secret"""
    if not secret:
        return webhook
    ts = str(round(time.time() * 1000))
    string_to_sign = "%s\n%s" % (ts, secret)
    sign = base64.b64encode(
        hmac.new(secret.encode("utf-8"), string_to_sign.encode("utf-8"),
                 digestmod=hashlib.sha256).digest()
    ).decode("utf-8")
    sep = "&" if "?" in webhook else "?"
    return "%s%stimestamp=%s&sign=%s" % (webhook, sep, ts, urllib.parse.quote(sign))


def _post(url, payload, channel):
    """按渠道判定业务状态码：飞书看 code/StatusCode，钉钉看 errcode。
    注意：缺字段不能当成成功，否则机器人报错会被静默吞掉。"""
    resp = httpx.post(url, json=payload, timeout=_TIMEOUT)
    try:
        data = resp.json()
    except ValueError:
        data = {"raw": resp.text[:200]}
    if channel == "dingtalk":
        ok = resp.status_code == 200 and data.get("errcode") == 0
    else:
        ok = resp.status_code == 200 and (data.get("code") == 0 or data.get("StatusCode") == 0)
    if not ok:
        raise RuntimeError(_friendly_error(channel, resp.status_code, data))
    return data


def send(channel, text):
    """向单个渠道推送，返回 (ok, message)"""
    text = _with_keyword(text)
    if channel == "feishu":
        webhook = cfg_get("feishu_webhook", "").strip()
        if not webhook:
            return False, "未配置飞书 webhook"
        url = _feishu_url(webhook, cfg_get("feishu_secret", "").strip())
        payload = {"msg_type": "text", "content": {"text": text}}
    elif channel == "dingtalk":
        webhook = cfg_get("dingtalk_webhook", "").strip()
        if not webhook:
            return False, "未配置钉钉 webhook"
        url = _dingtalk_url(webhook, cfg_get("dingtalk_secret", "").strip())
        payload = {"msgtype": "text", "text": {"content": text}}
    else:
        return False, "未知渠道"
    try:
        _post(url, payload, channel)
        return True, "发送成功"
    except Exception as e:
        return False, str(e)


def broadcast(title, lines, level="info"):
    """向所有已启用且已配置的渠道推送。level: info / success / warning / error"""
    if not _on("notify_enabled"):
        return {"skipped": "通知总开关已关闭"}
    tag = {"info": "[信息]", "success": "[成功]", "warning": "[提醒]", "error": "[失败]"}.get(level, "[信息]")
    text = "%s %s\n%s\n时间：%s（北京时间）" % (
        tag, title, "\n".join(lines), timeutil.now_text())
    result = {}
    for channel, label in (("feishu", "飞书"), ("dingtalk", "钉钉")):
        if cfg_get(channel + "_webhook", "").strip():
            ok, msg = send(channel, text)
            result[label] = {"ok": ok, "detail": msg}
    return result


def _human_bytes(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return "%.1f %s" % (n, unit)
        n /= 1024


MODE_NAMES = {
    "incremental": "增量备份", "full": "全量重下",
    "compare": "仅比对", "mirror": "镜像同步（会删除）",
    "recent": "最新日期补齐",
}


def notify_run_finished(run_id, mode, status, error, started, finished,
                        files_new, files_failed, bytes_transferred, **extra):
    """同步结束后推送结果"""
    if status == "success" and not _on("notify_on_success"):
        return {}
    if status != "success" and not _on("notify_on_failure"):
        return {}
    level = "success" if status == "success" else "error"
    title = "夸克备份到 NAS：%s" % ("完成" if status == "success" else "失败")
    stat_line = ("待下载文件：%d 个（本次不下载、不写盘）" % files_new) if mode == "compare" else (
        "新增下载：%d 个 / 跳过：%d 个 / 失败：%d 个 / 流量：%s" %
        (files_new, extra.get("files_skipped", 0), files_failed, _human_bytes(bytes_transferred)))
    lines = [
        "任务编号：#%s" % run_id,
        "模式：%s" % MODE_NAMES.get(mode, mode),
        "开始：%s / 结束：%s" % (started, finished),
        stat_line,
    ]
    if extra.get("verify_detail"):
        lines.append("完整性校验：%s" % extra["verify_detail"])
    if error:
        lines.append("错误：%s" % error[:300])
    lines.append("详情见管理面板「运行历史」")
    return broadcast(title, lines, level)


def notify_cookie_alert(reason):
    """夸克登录态失效告警（调度器控制每天最多一次）"""
    return broadcast(
        "夸克网盘登录态异常",
        ["面板检测到 Cookie 不可用，定时备份将被跳过。",
         "原因：%s" % str(reason)[:300],
         "处理：登录管理面板 → 备份设置 → 重新粘贴 Cookie 并保存。"],
        "warning",
    )


def test_channel(channel):
    """通知设置页的测试推送"""
    return send(channel, "【夸克备份面板】测试消息\n如果你在群里看到这条，说明机器人配置正确。")
