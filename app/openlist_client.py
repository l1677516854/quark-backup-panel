# -*- coding: utf-8 -*-
"""OpenList API 客户端：登录、存储管理、目录浏览、凭证健康检测

支持两种夸克凭证通道：
  - 扫码登录（默认）：QuarkTV 驱动，凭证是 refresh_token + device_id，可自动续期
  - 手动粘贴（兜底）：Quark 驱动，凭证是网页版 Cookie
两条通道互斥，写入挂载时会把已有存储的 driver 一并切换。
"""
import json
import time

import httpx

from . import config
from .db import cfg_get

_timeout = httpx.Timeout(30.0)

# OpenList 是本机 / 内网服务，必须绕过系统 HTTP_PROXY。
# 否则 127.0.0.1:5244 会被代理转发成 502 纯文本，面板误报「没有返回 JSON」。
_client = httpx.Client(timeout=_timeout, trust_env=False)


class OpenListError(Exception):
    pass


def _as_json(resp):
    """统一解析 JSON，把「不是 OpenList / 被代理拦截」讲清楚"""
    try:
        return resp.json()
    except ValueError:
        body = (resp.text or "")[:120].replace("\n", " ")
        raise OpenListError(
            "%s 返回的不是 JSON（HTTP %s，%s；正文：%s）。请确认该端口是 OpenList 服务"
            % (config.OPENLIST_URL, resp.status_code,
               resp.headers.get("content-type", "无 content-type"), body))


def _admin_token():
    if not config.OPENLIST_ADMIN_PASS:
        raise OpenListError("面板未配置 OPENLIST_ADMIN_PASS，无法登录 OpenList")
    try:
        resp = _client.post(
            config.OPENLIST_URL + "/api/auth/login",
            json={"username": config.OPENLIST_ADMIN_USER, "password": config.OPENLIST_ADMIN_PASS},
        )
    except httpx.RequestError as e:
        raise OpenListError("OpenList 服务未启动或地址不可达（%s）：%s。本机预览需先启动 openlist 容器"
                           % (config.OPENLIST_URL, e))
    data = _as_json(resp)
    if data.get("code") != 200:
        raise OpenListError("OpenList 登录失败（管理密码与容器不一致？）：%s" % data.get("message"))
    return data["data"]["token"]


def _headers():
    return {"Authorization": _admin_token()}


def ping():
    """系统自检用的连通性探测，同样绕过系统代理"""
    try:
        return _client.get(config.OPENLIST_URL + "/ping").status_code == 200
    except httpx.RequestError:
        return False


def list_quark_dirs(path="/quark"):
    """通过 OpenList 列目录（供目录选择器与 Cookie 健康检测共用）"""
    resp = _client.post(
        config.OPENLIST_URL + "/api/fs/list",
        json={"path": path, "password": "", "page": 1, "per_page": 100, "refresh": False},
        headers=_headers(),
    )
    data = _as_json(resp)
    if data.get("code") != 200:
        raise OpenListError(data.get("message") or "列目录失败")
    content = data.get("data", {}).get("content") or []
    return [
        {"name": f["name"], "is_dir": f.get("is_dir", False), "size": f.get("size", 0)}
        for f in content
    ]


def _find_quark_storage():
    resp = _client.get(config.OPENLIST_URL + "/api/admin/storage/list",
                       headers=_headers())
    data = _as_json(resp)
    if data.get("code") != 200:
        raise OpenListError("查询存储列表失败: %s" % data.get("message"))
    for s in data.get("data", {}).get("content", []):
        if s.get("mount_path") == config.QUARK_MOUNT_PATH:
            return s
    return None


def _storage_body(driver, addition):
    return {
        "mount_path": config.QUARK_MOUNT_PATH,
        "driver": driver,
        "order": 0,
        "remark": "夸克网盘备份源",
        "cache_expiration": 30,
        "status": "work",
        "web_proxy": False,
        "webdav_policy": "302_redirect",
        "down_proxy_url": "",
        "extract_folder": "",
        "enable_sign": False,
        "addition": json.dumps(addition, ensure_ascii=False),
    }


def _write_storage(driver, addition, label):
    """创建或更新挂载；已有存储会连同 driver 一起切换，避免残留另一种驱动的字段"""
    headers = _headers()
    existing = _find_quark_storage()
    if existing:
        existing["driver"] = driver
        existing["addition"] = json.dumps(addition, ensure_ascii=False)
        resp = _client.post(config.OPENLIST_URL + "/api/admin/storage/update",
                           json=existing, headers=headers)
    else:
        resp = _client.post(config.OPENLIST_URL + "/api/admin/storage/create",
                           json=_storage_body(driver, addition), headers=headers)
    data = _as_json(resp)
    if data.get("code") != 200:
        raise OpenListError("保存%s失败：%s" % (label, data.get("message")))
    time.sleep(1)
    return check_cookie_health()


def set_quark_cookie(cookie):
    """手动粘贴兜底：Quark（网页 Cookie）驱动"""
    cookie = cookie.strip()
    if not cookie:
        raise OpenListError("Cookie 不能为空")
    return _write_storage("Quark", {
        "cookie": cookie,
        "root_folder_id": "0",
        "order_by": "none",
        "order_direction": "asc",
    }, "Cookie")


def set_quark_refresh_token(refresh_token, device_id):
    """扫码登录主通道：QuarkTV 驱动，refresh_token 由 OpenList 自动续期。

    device_id 必须与扫码签名时用的完全一致，否则驱动请求签名对不上。
    """
    refresh_token = (refresh_token or "").strip()
    device_id = (device_id or "").strip()
    if not refresh_token:
        raise OpenListError("refresh_token 不能为空，请重新扫码")
    if not device_id:
        raise OpenListError("缺少 device_id，请重新扫码登录")
    return _write_storage("QuarkTV", {
        "refresh_token": refresh_token,
        "device_id": device_id,
        "query_token": "",
        "link_method": "download",
        "root_folder_id": "0",
        "order_by": "updated_at",
        "order_direction": "desc",
    }, "refresh_token")


def has_credential():
    """两种凭证任意一种已配置即可"""
    return bool(cfg_get("quark_refresh_token", "").strip()
                or cfg_get("quark_cookie", "").strip())


def apply_saved_credential():
    """用已保存的凭证重建挂载（容器重启 / 挂载被清空时自愈），优先 refresh_token"""
    token = cfg_get("quark_refresh_token", "").strip()
    if token:
        return set_quark_refresh_token(token, cfg_get("quark_device_id", ""))
    cookie = cfg_get("quark_cookie", "").strip()
    if cookie:
        return set_quark_cookie(cookie)
    raise OpenListError("尚未配置夸克凭证")


def check_cookie_health():
    """实际访问挂载目录验证凭证是否有效。

    区分「OpenList 底座没起 / 密码不对」与「夸克凭证本身失效」，
    前者不能算到扫码登录头上，否则页面会误报「登录态异常」。
    """
    try:
        list_quark_dirs(config.QUARK_MOUNT_PATH)
        return "ok"
    except Exception as e:
        msg = str(e)
        if ("未启动" in msg or "不是 JSON" in msg or "登录失败" in msg
                or "未配置 OPENLIST_ADMIN_PASS" in msg):
            raise OpenListError("OpenList 底座不可用，登录凭证本身未判定：%s" % msg)
        raise OpenListError("夸克凭证无效或网盘挂载异常（%s）" % msg)


def quark_storage_status():
    """返回 OpenList 侧夸克存储状态，用于仪表盘"""
    try:
        s = _find_quark_storage()
        if not s:
            return {"exists": False, "status": "未配置"}
        return {"exists": True, "status": s.get("status", "未知"),
                "id": s.get("id"), "mount_path": s.get("mount_path")}
    except Exception as e:
        return {"exists": False, "status": "查询失败: %s" % e}
