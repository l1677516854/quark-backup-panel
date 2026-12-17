# -*- coding: utf-8 -*-
"""夸克网盘扫码登录：QuarkTV 官方驱动同款流程（二维码由夸克服务端生成）。

为什么换掉网页版 CAS 扫码：
  旧版把 ``https://su.quark.cn/4_eMHBJ?token=...`` 自己编码成二维码，
  实测该短链 302 后的落地页里既没有 token 字面量、也没有 client_id，
  手机扫到的是与登录会话无关的通用页，必然提示「登录请求过期，请重新扫描登录」。
  新版二维码直接来自夸克 ``/oauth/authorize`` 返回的 qr_data（PNG base64），
  不存在参数拼错的问题；扫码确认后拿到 refresh_token，由 OpenList 自动续期。

接口、签名与常量来自 OpenListTeam/OpenList drivers/quark_uc_tv/{meta,util}.go，
本机已实测：authorize 返回 qr_data + query_token；未扫码 /oauth/code 返回
errno 11003「用户未确认授权」；/token 用假 code 返回 errno 11004「授权码Code无效」。
"""
import hashlib
import json
import os
import secrets
import threading
import time

import httpx

from . import openlist_client
from .db import cfg_set

_API = "https://open-api-drive.quark.cn"
_CODE_API = "https://api.extscreen.com/quarkdrive"   # 实测 http/https 均可，优先 https
_CLIENT_ID = "d3194e61504e493eb6222857bccfed94"
_SIGN_KEY = "kw2dvtd7p4t3pjl2d9ed9yc8yej8kw2d"
_APP_VER = "1.8.2.2"
_CHANNEL = "GENERAL"
_UA = ("Mozilla/5.0 (Linux; U; Android 13; zh-cn; M2004J7AC Build/UKQ1.231108.001) "
       "AppleWebKit/533.1 (KHTML, like Gecko) Mobile Safari/533.1")

# 本地会话兜底上限；夸克侧真正失效由 /oauth/code 的错误码判定
_SESSION_TTL = 300
_WAIT_ERRNO = 11003                       # 用户未确认授权
_EXPIRED_WORDS = ("过期", "失效", "超时", "expire", "expired", "timeout", "重新扫描", "invalid")

_DEVICE = {
    "app_ver": _APP_VER,
    "device_brand": "Xiaomi",
    "platform": "tv",
    "device_name": "M2004J7AC",
    "device_model": "M2004J7AC",
    "build_device": "M2004J7AC",
    "build_product": "M2004J7AC",
    "device_gpu": "Adreno (TM) 550",
    "activity_rect": "{}",
    "channel": _CHANNEL,
}

_sessions = {}
_lock = threading.Lock()


class QuarkLoginError(Exception):
    pass


def _new_client():
    # 取码、轮询、换 token 必须走同一出口 IP；默认不继承系统代理
    kwargs = dict(headers={"User-Agent": _UA, "Accept": "application/json, text/plain, */*"},
                  timeout=httpx.Timeout(20.0), follow_redirects=True, trust_env=False)
    proxy = os.getenv("QUARK_LOGIN_PROXY", "").strip()
    if proxy:
        kwargs["proxy"] = proxy
    return httpx.Client(**kwargs)


def _sign(pathname, method, device_id):
    """OpenList 的 generateReqSign：x-pan-token = sha256(METHOD&path&ts&signKey)"""
    ts = str(int(time.time() * 1000))
    req_id = hashlib.md5((device_id + ts).encode()).hexdigest()
    x_pan_token = hashlib.sha256(
        (method + "&" + pathname + "&" + ts + "&" + _SIGN_KEY).encode()).hexdigest()
    headers = {"x-pan-tm": ts, "x-pan-token": x_pan_token,
               "x-pan-client-id": _CLIENT_ID}
    params = dict(_DEVICE)
    params.update({"req_id": req_id, "access_token": "", "device_id": device_id})
    return headers, params


def _drop(sid):
    with _lock:
        sess = _sessions.pop(sid, None)
    if sess:
        try:
            sess["client"].close()
        except Exception:
            pass


def _gc():
    now = time.time()
    with _lock:
        stale = [k for k, v in _sessions.items() if now - v["created"] > _SESSION_TTL]
    for k in stale:
        _drop(k)


def start():
    """向夸克申请二维码，返回可直接给 <img src> 用的 PNG data URL"""
    _gc()
    device_id = hashlib.md5((str(time.time()) + secrets.token_hex(8)).encode()).hexdigest()
    client = _new_client()
    path = "/oauth/authorize"
    extra = {"auth_type": "code", "client_id": _CLIENT_ID, "scope": "netdisk",
             "qrcode": "1", "qr_width": "460", "qr_height": "460"}
    try:
        headers, params = _sign(path, "GET", device_id)
        params.update(extra)
        r = client.get(_API + path, params=params, headers=headers)
        data = r.json()
    except Exception as e:
        client.close()
        raise QuarkLoginError("请求夸克二维码接口失败：%s" % e)
    qr_data = (data.get("qr_data") or "").strip()
    query_token = (data.get("query_token") or "").strip()
    if not qr_data or not query_token:
        client.close()
        raise QuarkLoginError("夸克未返回二维码：%s" % json.dumps(data, ensure_ascii=False)[:200])
    sid = secrets.token_hex(12)
    with _lock:
        _sessions[sid] = {"client": client, "device_id": device_id,
                          "query_token": query_token, "created": time.time()}
    return {"sid": sid, "qr_data_url": "data:image/png;base64," + qr_data,
            "expires_in": _SESSION_TTL, "qr_kind": "QuarkTV"}


def _exchange_token(client, device_id, code):
    """用授权码换 refresh_token（OpenList getRefreshTokenByTV）"""
    ts = str(int(time.time() * 1000))
    req_id = hashlib.md5((device_id + ts).encode()).hexdigest()
    body = dict(_DEVICE)
    body.update({"req_id": req_id, "device_id": device_id, "code": code})
    r = client.post(_CODE_API + "/token", json=body)
    data = r.json()
    payload = data.get("data") or {}
    token = (payload.get("refresh_token") or "").strip()
    if data.get("code") != 200 or not token or payload.get("status") not in (0, None):
        raise QuarkLoginError("换取 refresh_token 失败：%s" %
                              (payload.get("error_info") or data.get("message") or r.text[:150]))
    return token


def _is_expired(errno, info):
    low = (info or "").lower()
    if any(word in low for word in _EXPIRED_WORDS):
        return True
    # 授权码无效（11004）通常意味着 query_token/code 已作废，按过期换码处理
    return errno == 11004


def poll(sid):
    """前端每 2 秒调一次；返回 waiting / success / expired / error"""
    with _lock:
        sess = _sessions.get(sid)
    if not sid or not sess:
        return {"state": "expired", "detail": "二维码会话已失效",
                "auto_refresh": True, "remaining": 0}

    elapsed = time.time() - sess["created"]
    if elapsed > _SESSION_TTL:
        _drop(sid)
        return {"state": "expired", "detail": "二维码超过 %d 秒未确认" % _SESSION_TTL,
                "auto_refresh": True, "remaining": 0}
    remaining = max(0, int(_SESSION_TTL - elapsed))

    client = sess["client"]
    path = "/oauth/code"
    try:
        headers, params = _sign(path, "GET", sess["device_id"])
        params.update({"client_id": _CLIENT_ID, "scope": "netdisk",
                       "query_token": sess["query_token"]})
        r = client.get(_API + path, params=params, headers=headers)
        data = r.json()
    except Exception as e:
        return {"state": "error", "detail": "查询扫码状态失败：%s" % e,
                "remaining": remaining}

    errno = data.get("errno")
    info = str(data.get("error_info") or data.get("message") or "")
    code = data.get("code")
    if data.get("status") == 0 and isinstance(code, str) and code:
        # 手机已确认授权，拿 refresh_token 并写入挂载
        try:
            refresh_token = _exchange_token(client, sess["device_id"], code)
        except QuarkLoginError as e:
            return {"state": "error", "detail": str(e), "remaining": remaining}
        cfg_set("quark_refresh_token", refresh_token)
        cfg_set("quark_device_id", sess["device_id"])
        cfg_set("quark_cookie", "")          # 两条凭证通道互斥，以扫码为准
        cfg_set("cookie_source", "扫码登录（QuarkTV）")
        cfg_set("cookie_updated_at", time.strftime("%Y-%m-%d %H:%M:%S"))
        warning = ""
        try:
            openlist_client.set_quark_refresh_token(refresh_token, sess["device_id"])
            cfg_set("cookie_status", "ok")
        except Exception as e:
            cfg_set("cookie_status", "invalid")
            warning = "凭证已保存，但自动写入挂载失败：%s" % str(e)[:250]
        _drop(sid)
        return {"state": "success",
                "detail": "登录成功，refresh_token 已自动获取并写入挂载",
                "warning": warning, "credential_length": len(refresh_token)}

    if _is_expired(errno, info):
        _drop(sid)
        return {"state": "expired", "detail": "夸克提示「%s」，二维码已失效" % (info or errno),
                "auto_refresh": True, "remaining": 0}
    # 11003「用户未确认授权」及其它未知码都按等待处理，不猜含义
    return {"state": "waiting", "detail": "等待手机确认授权",
            "remaining": remaining}


def cancel(sid):
    _drop(sid)
    return {"ok": True}
