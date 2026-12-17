# -*- coding: utf-8 -*-
"""发布程序本地 HTTP 接口与静态文件服务。"""
import json
import os
import traceback
from http.server import BaseHTTPRequestHandler

import config_store
import packer
import remote

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "QuarkPublisher/1.0"

    def log_message(self, fmt, *args):
        # 控制台保留访问记录，方便看发布程序有没有被调用
        print("[publisher] " + (fmt % args))

    def _json(self, obj, code=200):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _static(self, rel):
        base = os.path.realpath(config_store.STATIC_DIR)
        full = os.path.realpath(os.path.join(base, rel.replace("\\", "/")))
        if not (full == base or full.startswith(base + os.sep)) or not os.path.isfile(full):
            return self._json({"error": "找不到文件"}, 404)
        ext = os.path.splitext(full)[1].lower()
        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _merged(self, body):
        cfg = config_store.load()
        cfg.update(body or {})
        return cfg

    def _route_get(self, path):
        if path == "/api/config":
            return {"ok": True, "config": config_store.load()}
        if path == "/api/defaults":
            return {"ok": True, "project_root": config_store.PROJECT_ROOT,
                    "suggested_local_dir": config_store.DEFAULTS["local_dir"]}
        if path == "/api/remote/info":
            return {"ok": True, "result": remote.info(config_store.load())}
        if path == "/api/remote/logs":
            return {"ok": True, "result": remote.logs(config_store.load())}
        return None

    def _route_post(self, path, body):
        cfg = self._merged(body)
        if path == "/api/config":
            return {"ok": True, "config": config_store.save(body)}
        if path == "/api/local-check":
            root = str(cfg.get("local_dir", "")).strip()
            return {"ok": True, "root": root, "exists": os.path.isdir(root),
                    "has_app": os.path.isdir(os.path.join(root, "app")),
                    "has_static": os.path.isdir(os.path.join(root, "static")),
                    "version": packer.detect_version(root)}
        if path == "/api/verify":
            return {"ok": True, "result": remote.verify(cfg)}
        if path == "/api/pack":
            return {"ok": True, "package": packer.build(cfg)}
        if path == "/api/upload":
            # 只允许上传 dist/ 里刚打出来的包，不接受任意路径。
            name = os.path.basename(str(body.get("name", "")))
            pkg_path = os.path.join(config_store.DIST_DIR, name)
            if not name.endswith((".tar.gz", ".tgz")) or not os.path.isfile(pkg_path):
                raise ValueError("找不到升级包：%s" % (name or "(空)"))
            pkg = {"path": pkg_path, "name": name,
                   "sha256": packer.sha256_file(pkg_path)}
            result = remote.apply(cfg, pkg, bool(cfg.get("auto_restart", True)))
            return {"ok": True, "result": result}
        if path == "/api/publish":
            pkg = packer.build(cfg)
            result = remote.apply(cfg, pkg, bool(cfg.get("auto_restart", True)))
            return {"ok": True, "package": pkg, "result": result}
        if path == "/api/remote/rollback":
            return {"ok": True, "result": remote.rollback(cfg)}
        if path == "/api/remote/restart":
            return {"ok": True, "result": remote.restart(cfg)}
        if path == "/api/remote/info":
            return {"ok": True, "result": remote.info(cfg)}
        if path == "/api/remote/logs":
            return {"ok": True, "result": remote.logs(cfg)}
        return None

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        if path.startswith("/api/"):
            try:
                result = self._route_get(path)
                if result is None:
                    return self._json({"error": "未知接口"}, 404)
                return self._json(result)
            except remote.RemoteError as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:
                traceback.print_exc()
                return self._json({"error": "读取失败：%s" % e}, 500)
        if path in ("/", "/index.html"):
            return self._static("index.html")
        if path.startswith("/static/"):
            return self._static(path[len("/static/"):])
        return self._json({"error": "未知路径"}, 404)

    def do_POST(self):
        path = self.path.split("?")[0]
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
                if not isinstance(body, dict):
                    body = {}
            except (ValueError, UnicodeDecodeError):
                body = {}
            result = self._route_post(path, body)
            if result is None:
                return self._json({"error": "未知接口"}, 404)
            return self._json(result)
        except (packer.PackError, remote.RemoteError, ValueError) as e:
            return self._json({"error": str(e)}, 400)
        except Exception as e:
            traceback.print_exc()
            return self._json({"error": "发布程序内部错误：%s" % e}, 500)
