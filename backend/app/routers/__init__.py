"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import cross_module, placement_api, resource

# 固定路径的入柜路由必须先于通用 /{module} 资源路由注册。
ROUTERS = [cross_module, placement_api, resource]
