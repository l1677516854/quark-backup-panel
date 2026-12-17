# -*- coding: utf-8 -*-
"""配置：夸克登录、备份目录、调度、同步策略"""
import time

from fastapi import APIRouter, Body, HTTPException, Query

from .. import config, defaults, openlist_client, scheduler
from ..auth import require_login
from ..db import cfg_all, cfg_get, cfg_set

router = APIRouter(tags=["配置"])


def _public_config():
    raw = {**defaults.DEFAULTS, **cfg_all()}
    out = {}
    has = {}
    for key in defaults.EDITABLE_KEYS:
        value = str(raw.get(key, ""))
        if key in defaults.SENSITIVE_KEYS:
            has[key] = bool(value)
            out[key] = defaults.mask(value)
        else:
            out[key] = value
    # 扫码登录用的是 refresh_token，不在可编辑项里，单独给前端一个「是否已登录」标志
    has["credential_configured"] = openlist_client.has_credential()
    return out, has


@router.get("/config")
def get_config(_: int = require_login):
    conf, has = _public_config()
    return {
        "config": conf,
        "has": has,
        "backup_root": config.BACKUP_ROOT,
        "quark_mount_path": config.QUARK_MOUNT_PATH,
        "next_run_time": scheduler.next_run_time(),
    }


def _save_items(items):
    """逐项校验并落库，返回 (保存数, 新cookie或None, 警告列表)"""
    warnings = []
    count = 0
    new_cookie = None
    for key, value in items.items():
        if key not in defaults.EDITABLE_KEYS:
            continue
        value = str(value)
        if key in defaults.SENSITIVE_KEYS and value.startswith(defaults.MASK_PREFIX):
            continue  # 掩码 = 不修改
        ok, result = defaults.validate(key, value)
        if not ok:
            raise HTTPException(400, "%s: %s" % (key, result))
        cfg_set(key, result)
        count += 1
        if key == "quark_cookie" and result:
            new_cookie = result
    return count, new_cookie, warnings


def _apply_cookie(cookie):
    """手动粘贴兜底：切回 Quark（Cookie）驱动；未就绪时保留配置并给出警告"""
    cfg_set("quark_refresh_token", "")       # 两条凭证通道互斥
    cfg_set("quark_device_id", "")
    cfg_set("cookie_source", "手动粘贴（网页 Cookie）")
    cfg_set("cookie_updated_at", time.strftime("%Y-%m-%d %H:%M:%S"))
    try:
        openlist_client.set_quark_cookie(cookie)
        cfg_set("cookie_status", "ok")
        return ""
    except Exception as e:
        cfg_set("cookie_status", "invalid")
        return "Cookie 已保存到面板，但挂载未生效：%s" % str(e)[:300]


@router.post("/config")
def save_config(payload: dict = Body(...), _: int = require_login):
    items = payload.get("config") or payload
    if not isinstance(items, dict):
        raise HTTPException(400, "配置格式错误")
    if items.get("sync_mode") == "mirror" and not payload.get("confirm_mirror"):
        raise HTTPException(400, "镜像同步会删除目标端多余文件，请先在页面上二次确认")
    count, cookie, _ = _save_items(items)
    warning = _apply_cookie(cookie) if cookie else ""
    next_run = scheduler.reload()
    return {"ok": True, "saved": count, "warning": warning, "next_run_time": next_run}


@router.post("/quark/cookie")
def save_cookie(payload: dict = Body(...), _: int = require_login):
    cookie = str(payload.get("cookie", "")).strip()
    if not cookie:
        raise HTTPException(400, "Cookie 不能为空")
    if cookie.startswith(defaults.MASK_PREFIX):
        raise HTTPException(400, "请粘贴完整 Cookie，不要提交掩码")
    cfg_set("quark_cookie", cookie)
    warning = _apply_cookie(cookie)
    return {"ok": True, "warning": warning, "status": cfg_get("cookie_status")}


@router.get("/quark/status")
def quark_status(_: int = require_login):
    storage = openlist_client.quark_storage_status()
    result = {"storage": storage, "cookie_configured": openlist_client.has_credential(),
              "credential_kind": "QuarkTV" if cfg_get("quark_refresh_token", "") else
                                 ("Quark" if cfg_get("quark_cookie", "") else ""),
              "cookie_status": cfg_get("cookie_status", "unknown"), "health": "unknown",
              "cookie_source": cfg_get("cookie_source", ""),
              "cookie_updated_at": cfg_get("cookie_updated_at", ""), "detail": ""}
    if result["cookie_configured"]:
        try:
            openlist_client.check_cookie_health()
            result["health"] = "ok"
            cfg_set("cookie_status", "ok")
        except Exception as e:
            result["health"] = "invalid"
            result["detail"] = str(e)[:300]
            cfg_set("cookie_status", "invalid")
    else:
        result["detail"] = "尚未登录夸克账号，请点「扫码登录夸克」"
    return result


@router.get("/quark/dirs")
def quark_dirs(path: str = Query(default="/quark"), _: int = require_login):
    if not path.startswith("/"):
        raise HTTPException(400, "目录必须以 / 开头")
    try:
        items = openlist_client.list_quark_dirs(path)
    except Exception as e:
        raise HTTPException(502, "无法读取网盘目录：%s" % str(e)[:300])
    return {"path": path, "dirs": [i for i in items if i["is_dir"]],
            "file_count": sum(1 for i in items if not i["is_dir"]),
            "total": len(items)}
