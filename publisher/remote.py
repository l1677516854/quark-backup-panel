# -*- coding: utf-8 -*-
"""与 NAS 上套件面板的通信（只用标准库 urllib）。

显式禁用系统代理：内网 NAS 地址不该被本机 HTTP_PROXY / git 代理劫持。
"""
import base64
import json
import urllib.error
import urllib.request


class RemoteError(Exception):
    pass


def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _url(cfg, path):
    base = str(cfg.get("server_url", "")).strip().rstrip("/")
    if not base:
        raise RemoteError("请先填写服务器端程序地址")
    if not base.startswith(("http://", "https://")):
        raise RemoteError("地址要以 http:// 开头，例如 http://192.168.1.50:8600")
    return base + "/api" + path


def _parse(raw):
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        text = raw[:160].decode("utf-8", "replace")
        raise RemoteError("服务器返回的不是 JSON（地址是否指向面板 8600 端口？）：%s" % text)


def _request(req, timeout=30):
    try:
        with _opener().open(req, timeout=timeout) as resp:
            return _parse(resp.read())
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            data = json.loads(raw.decode("utf-8"))
            msg = data.get("detail") or data.get("message") or "HTTP %s" % e.code
        except Exception:
            msg = "HTTP %s" % e.code
        raise RemoteError("服务器返回 %s：%s" % (e.code, msg))
    except urllib.error.URLError as e:
        raise RemoteError("连不上服务器：%s（检查 IP、8600 端口、套件是否已启动）" % e.reason)
    except OSError as e:
        raise RemoteError("网络错误：%s" % e)


def login(cfg):
    payload = json.dumps({
        "username": str(cfg.get("username", "admin")),
        "password": str(cfg.get("password", "")),
    }).encode("utf-8")
    req = urllib.request.Request(
        _url(cfg, "/auth/login"), data=payload,
        headers={"Content-Type": "application/json"}, method="POST")
    data = _request(req)
    if not data.get("token"):
        raise RemoteError("登录成功但没拿到令牌")
    return data["token"]


def _auth(cfg):
    if cfg.get("auth_mode") == "password":
        return {"Authorization": "Bearer " + login(cfg)}
    token = str(cfg.get("token", "")).strip()
    if not token:
        raise RemoteError("请先填升级令牌（NAS 面板 → 远程升级 页里复制）")
    return {"X-Upgrade-Token": token}


def _get(cfg, path):
    req = urllib.request.Request(_url(cfg, path), headers=_auth(cfg), method="GET")
    return _request(req)


def verify(cfg):
    return _get(cfg, "/upgrade/verify")


def info(cfg):
    return _get(cfg, "/upgrade/info")


def logs(cfg):
    return _get(cfg, "/upgrade/logs?lines=80")


def _post_json(cfg, path, payload):
    headers = _auth(cfg)
    headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        _url(cfg, path), data=json.dumps(payload).encode("utf-8"),
        headers=headers, method="POST")
    return _request(req)


def rollback(cfg):
    return _post_json(cfg, "/upgrade/rollback", {})


def restart(cfg):
    return _post_json(cfg, "/upgrade/restart", {})


def apply(cfg, pkg, auto_restart=True):
    with open(pkg["path"], "rb") as f:
        body = f.read()
    note = base64.b64encode(str(cfg.get("note", "")).encode("utf-8")).decode("ascii")
    headers = _auth(cfg)
    headers.update({
        "Content-Type": "application/octet-stream",
        "X-Package-Sha256": pkg["sha256"],
        "X-Upgrade-Note": note,
        "X-Package-Name": pkg["name"],
        "X-Auto-Restart": "1" if auto_restart else "0",
    })
    req = urllib.request.Request(
        _url(cfg, "/upgrade/apply"), data=body, headers=headers, method="POST")
    return _request(req, timeout=180)
