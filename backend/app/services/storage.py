"""库房管理领域服务：关联调阅记录、温湿度监控。"""
from __future__ import annotations
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class StorageService(BaseModuleService):
    MODULE = "storage"
    ENTITY = "库房位置"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["库房编号", "架号", "层号", "容量", "温控范围", "湿度范围", "管理员", "备注"]
    REQUIRED_FIELDS = ["库房编号", "架号", "层号"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交库房位置": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def domain_snapshot(self) -> dict[str, Any]:
        rows = store.rows(self.MODULE)
        by_status = {
            status: sum(1 for row in rows if row.get("status") == status)
            for status in self.STATUS_ORDER
        }
        # 关联调阅记录
        lend_rows = store.rows("lend")
        # 关联温湿度监控
        temp_rows = store.rows("temp_monitor")
        return {
            "module": self.MODULE, "entity": self.ENTITY,
            "artifact": f"{self.ENTITY}状态记录", "count": len(rows),
            "by_status": by_status, "abnormal": sum(1 for r in rows if r.get("abnormal")),
            "related_lend_records": len(lend_rows),
            "related_temp_records": len(temp_rows),
        }