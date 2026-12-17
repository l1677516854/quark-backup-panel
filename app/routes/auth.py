# -*- coding: utf-8 -*-
"""登录 / 改密 / 退出"""
from fastapi import APIRouter, Body, Header, HTTPException

from .. import auth as auth_svc
from ..db import get_db

router = APIRouter(prefix="/auth", tags=["认证"])


@router.post("/login")
def login(payload: dict = Body(...)):
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    info = auth_svc.verify_password(username, password)
    if not info:
        raise HTTPException(401, "账号或密码错误")
    token = auth_svc.issue_token(info["user_id"])
    return {"token": token, "must_change": info["must_change"], "username": username}


@router.get("/me")
def me(user_id: int = auth_svc.require_login):
    with get_db() as conn:
        row = conn.execute("SELECT username, must_change FROM users WHERE id=?",
                           (user_id,)).fetchone()
    return {"username": row["username"], "must_change": bool(row["must_change"])}


@router.post("/change-password")
def change_password(payload: dict = Body(...), user_id: int = auth_svc.require_login):
    old = str(payload.get("old_password", ""))
    new = str(payload.get("new_password", ""))
    with get_db() as conn:
        row = conn.execute("SELECT username FROM users WHERE id=?", (user_id,)).fetchone()
    if not row or not auth_svc.verify_password(row["username"], old):
        raise HTTPException(400, "原密码错误")
    if len(new) < 8:
        raise HTTPException(400, "新密码至少 8 位")
    auth_svc.change_password(user_id, new)
    return {"ok": True, "message": "密码已修改"}


@router.post("/logout")
def logout(authorization: str = Header(default="")):
    token = authorization.replace("Bearer ", "").strip()
    if token:
        with get_db() as conn:
            conn.execute("DELETE FROM tokens WHERE token=?", (token,))
    return {"ok": True}
