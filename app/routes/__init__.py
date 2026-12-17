# -*- coding: utf-8 -*-
"""API 路由包"""
from fastapi import APIRouter

from . import (auth, backup_api, history_api, login_api, nas_api, notify_api,
               settings_api, system_api, upgrade_api)

api = APIRouter(prefix="/api")
api.include_router(auth.router)
api.include_router(login_api.router)
api.include_router(settings_api.router)
api.include_router(nas_api.router)
api.include_router(backup_api.router)
api.include_router(notify_api.router)
api.include_router(history_api.router)
api.include_router(system_api.router)
api.include_router(upgrade_api.router)
