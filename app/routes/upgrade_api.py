# -*- coding: utf-8 -*-
"""远程升级 HTTP 接口：发布程序与面板页面共用。

凭据两种二选一：
  1) X-Upgrade-Token: 面板「远程升级」页里的升级令牌（发布程序推荐）
  2) Authorization: Bearer <面板登录 token>（管理员账号密码登录后拿到）
升级包用 application/octet-stream 直接传 tar.gz 原始字节，不依赖 multipart。
"""
import hashlib
import os
import secrets

from fastapi import APIRouter, Body, HTTPException, Request

from .. import auth, config, upgrade_config
from ..services import upgrade_package, upgrade_service

router = APIRouter(prefix="/upgrade", tags=["远程升级"])


def _authenticate(request):
    token = request.headers.get("x-upgrade-token", "")
    if token and upgrade_config.verify_token(token):
        return "upgrade-token"
    try:
        auth.current_user(request.headers.get("authorization", ""))
        return "session"
    except HTTPException:
        raise HTTPException(401, "升级凭据无效：请填面板「远程升级」页的升级令牌，"
                                "或用管理员账号密码登录")


def _client(request):
    return request.client.host if request.client else ""


@router.get("/verify")
def verify(request: Request):
    """发布程序的「测试连接」：只验证凭据和套件是否可写。"""
    mode = _authenticate(request)
    info = upgrade_service.info()
    return {"ok": True, "auth": mode, "version": info["version"],
            "code_dir": info["code_dir"], "code_writable": info["code_writable"],
            "runtime_available": info["runtime_available"],
            "max_package_mb": info["max_package_mb"]}


@router.get("/info")
def info(request: Request):
    _authenticate(request)
    return upgrade_service.info()


@router.get("/token")
def get_token(_: int = auth.require_login):
    """只有面板登录态能看令牌；首次打开自动生成。"""
    return {"token": upgrade_config.get_token(), "info": upgrade_config.token_info()}


@router.post("/token/reset")
def reset_token(_: int = auth.require_login):
    return {"token": upgrade_config.reset_token()}


@router.get("/logs")
def logs(request: Request, lines: int = 80):
    _authenticate(request)
    return {"lines": upgrade_config.tail(max(1, min(lines, 300)))}


@router.get("/backups")
def backup_list(request: Request):
    _authenticate(request)
    return {"backups": upgrade_service.backups()}


@router.post("/apply")
async def apply(request: Request):
    _authenticate(request)
    expect = (request.headers.get("x-package-sha256", "") or "").strip().lower()
    note = upgrade_config.decode_note(request.headers.get("x-upgrade-note", ""))
    auto_restart = request.headers.get("x-auto-restart", "1") != "0"
    os.makedirs(upgrade_service.INCOMING_DIR, exist_ok=True)
    path = os.path.join(upgrade_service.INCOMING_DIR,
                        "upg-" + secrets.token_hex(8) + ".tar.gz")
    digest = hashlib.sha256()
    total = 0
    try:
        with open(path, "wb") as f:
            async for chunk in request.stream():
                total += len(chunk)
                if total > config.UPGRADE_MAX_BYTES:
                    raise HTTPException(413, "升级包超过 %d MB 上限"
                                        % (config.UPGRADE_MAX_BYTES // 1048576))
                digest.update(chunk)
                f.write(chunk)
    except Exception:
        if os.path.isfile(path):
            os.remove(path)
        raise
    if total == 0:
        if os.path.isfile(path):
            os.remove(path)
        raise HTTPException(400, "升级包为空")
    if expect and expect != digest.hexdigest():
        if os.path.isfile(path):
            os.remove(path)
        raise HTTPException(400, "升级包 SHA256 校验失败，可能传输损坏，已拒绝安装")
    try:
        return upgrade_service.apply(path, note, _client(request), auto_restart)
    except (upgrade_service.UpgradeError, upgrade_package.PackageError) as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        upgrade_config.log("apply 未预期异常：%s" % e)
        raise HTTPException(500, "升级失败：%s" % e)


@router.post("/rollback")
def rollback(request: Request, payload: dict = Body(default=None)):
    _authenticate(request)
    payload = payload or {}
    try:
        return upgrade_service.rollback(str(payload.get("backup_id", "")), _client(request))
    except upgrade_service.UpgradeError as e:
        raise HTTPException(400, str(e))


@router.post("/restart")
def restart(request: Request):
    _authenticate(request)
    ok, msg = upgrade_service.restart_panel()
    upgrade_config.log("手工重启面板 ok=%s" % ok)
    return {"ok": ok, "message": msg}
