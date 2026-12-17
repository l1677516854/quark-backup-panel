# -*- coding: utf-8 -*-
"""认证：登录 / 令牌 / 首次改密"""
import hashlib
import os
import secrets
import time

from fastapi import Depends, HTTPException, Header

from .config import DEFAULT_ADMIN_PASSWORD, TOKEN_TTL_SECONDS
from .db import get_db


def _hash(password, salt):
    return hashlib.sha256((salt + password).encode("utf-8")).hexdigest()


def ensure_admin_user():
    with get_db() as conn:
        row = conn.execute("SELECT id FROM users WHERE username='admin'").fetchone()
        if not row:
            salt = secrets.token_hex(8)
            conn.execute(
                "INSERT INTO users(username, password_hash, must_change) VALUES('admin', ?, 1)",
                (_hash(DEFAULT_ADMIN_PASSWORD, salt) + ":" + salt,),
            )


def verify_password(username, password):
    with get_db() as conn:
        row = conn.execute("SELECT id, password_hash, must_change FROM users WHERE username=?",
                           (username,)).fetchone()
    if not row:
        return None
    stored, salt = row["password_hash"].split(":")
    if _hash(password, salt) != stored:
        return None
    return {"user_id": row["id"], "must_change": bool(row["must_change"])}


def issue_token(user_id):
    token = secrets.token_hex(24)
    with get_db() as conn:
        conn.execute("DELETE FROM tokens WHERE expires_at < ?", (int(time.time()),))
        conn.execute("INSERT INTO tokens(token, user_id, expires_at) VALUES(?, ?, ?)",
                     (token, user_id, int(time.time()) + TOKEN_TTL_SECONDS))
    return token


def change_password(user_id, new_password):
    salt = secrets.token_hex(8)
    with get_db() as conn:
        conn.execute("UPDATE users SET password_hash=?, must_change=0 WHERE id=?",
                     (_hash(new_password, salt) + ":" + salt, user_id))


def current_user(authorization: str = Header(default="")):
    token = authorization.replace("Bearer ", "").strip()
    if not token:
        raise HTTPException(401, "未登录")
    with get_db() as conn:
        row = conn.execute("SELECT user_id, expires_at FROM tokens WHERE token=?",
                           (token,)).fetchone()
    if not row or row["expires_at"] < int(time.time()):
        raise HTTPException(401, "登录已过期")
    return row["user_id"]


require_login = Depends(current_user)
