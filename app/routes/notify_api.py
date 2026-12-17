# -*- coding: utf-8 -*-
"""通知渠道测试"""
from fastapi import APIRouter, Body, HTTPException

from .. import notify
from ..auth import require_login

router = APIRouter(prefix="/notify", tags=["通知"])


@router.post("/test")
def test(payload: dict = Body(...), _: int = require_login):
    channel = str(payload.get("channel", ""))
    if channel not in ("feishu", "dingtalk"):
        raise HTTPException(400, "渠道只能是 feishu 或 dingtalk")
    ok, detail = notify.test_channel(channel)
    return {"ok": ok, "channel": channel, "detail": detail}


@router.post("/broadcast-test")
def broadcast_test(_: int = require_login):
    result = notify.broadcast("通知联调测试",
                              ["这条消息会发给所有已启用并已填写 webhook 的渠道。"], "info")
    return {"result": result}
