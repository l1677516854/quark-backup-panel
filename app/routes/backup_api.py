# -*- coding: utf-8 -*-
"""立即运行 / 停止 / 实时进度"""
from fastapi import APIRouter, Body, HTTPException

from .. import defaults, openlist_client, sync_engine
from ..auth import require_login
from ..db import cfg_get

router = APIRouter(prefix="/backup", tags=["备份"])

MODE_DESC = [
    {"value": "incremental", "label": "增量备份", "desc": "目标端已存在同名同大小的文件跳过，只下新增/变化的（推荐）"},
    {"value": "full", "label": "全量重下", "desc": "忽略已有文件时间戳，把源目录整个重下一遍"},
    {"value": "compare", "label": "仅比对", "desc": "不下载任何文件，只列出目标端缺失的文件"},
    {"value": "mirror", "label": "镜像同步", "desc": "危险：删除目标端在源端已不存在的文件，需二次确认"},
    {"value": "recent", "label": "最新日期补齐", "desc": "按备份日期比对：以本地库已存在的最新日期为基准，只补该日期当天及其后缺失的文件，并复查基准日是否齐全"},
]


@router.get("/modes")
def modes(_: int = require_login):
    return {"modes": MODE_DESC, "current": cfg_get("sync_mode", "incremental")}


@router.post("/run")
def run(payload: dict = Body(default={}), _: int = require_login):
    mode = str(payload.get("mode") or cfg_get("sync_mode", "incremental"))
    if mode not in defaults.SYNC_MODES:
        raise HTTPException(400, "同步模式取值非法")
    if mode == "mirror" and not payload.get("confirm_mirror"):
        raise HTTPException(400, "镜像同步会删除目标端文件，请二次确认")
    if not openlist_client.has_credential():
        raise HTTPException(400, "请先在「备份设置」里扫码登录夸克账号")
    try:
        started = sync_engine.start_run(mode=mode, trigger_type="manual")
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not started:
        raise HTTPException(409, "已有备份任务在运行")
    return {"ok": True, "mode": mode, "progress": sync_engine.get_progress()}


@router.post("/stop")
def stop(_: int = require_login):
    return {"ok": sync_engine.stop_run()}


@router.get("/progress")
def progress(_: int = require_login):
    return sync_engine.get_progress()
