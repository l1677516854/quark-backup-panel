# -*- coding: utf-8 -*-
"""夸克扫码登录接口"""
from fastapi import APIRouter, Body, HTTPException, Query

from .. import quark_login
from ..auth import require_login

router = APIRouter(prefix="/quark/login", tags=["夸克登录"])


@router.post("/start")
def start(_: int = require_login):
    try:
        return quark_login.start()
    except quark_login.QuarkLoginError as e:
        raise HTTPException(502, str(e))


@router.get("/poll")
def poll(sid: str = Query(...), _: int = require_login):
    return quark_login.poll(sid)


@router.post("/cancel")
def cancel(payload: dict = Body(default={}), _: int = require_login):
    return quark_login.cancel(str(payload.get("sid", "")))
