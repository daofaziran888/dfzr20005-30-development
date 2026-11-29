"""业务路由汇总：离线称重交班独立路由 + 通用资源路由。"""
from __future__ import annotations

from app.routers import resource, weigh

ROUTERS = [weigh, resource]
