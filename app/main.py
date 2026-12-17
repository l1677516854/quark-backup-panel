# -*- coding: utf-8 -*-
"""应用入口"""
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, config, scheduler
from .auth import ensure_admin_user
from .db import init_db
from .routes import api

STATIC_DIR = os.path.join(config.CODE_DIR, "static")
if not os.path.isdir(STATIC_DIR):
    STATIC_DIR = os.path.join(config.BASE_DIR, "static")


@asynccontextmanager
async def lifespan(_app):
    init_db()
    ensure_admin_user()
    scheduler.start()
    yield
    scheduler.shutdown()


class _NoCacheStatic(StaticFiles):
    """静态资源每次重新校验。

    远程升级只替换代码文件，如果浏览器继续用强缓存的旧 JS/CSS，
    页面会一直显示旧逻辑（例如早已删掉的「给 QuarkBackup 勾读写」提示），
    看起来就像后端没修。未变化时仍走 304，开销可忽略。
    """
    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "no-cache, max-age=0, must-revalidate"
        return resp


app = FastAPI(title="网盘备份管理面板", version=__version__, lifespan=lifespan)
app.include_router(api)
app.mount("/static", _NoCacheStatic(directory=STATIC_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"),
                        headers={"Cache-Control": "no-store"})


@app.get("/favicon.ico")
def favicon():
    # 204 不允许带响应体，之前返回 JSONResponse({}, 204) 会让 uvicorn 抛
    # "Response content longer than Content-Length"
    return Response(status_code=204)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=config.PANEL_PORT, reload=False)
