"""Durable module records; a write transaction holds its snapshot through validation."""
from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3

from app.seed import SEED_INTERNAL, SEED_ROWS

# 内部业务台账：不与 20 个公开业务模块混排，避免概览与健康检查把
# 入柜安排、签收明细、容量调整误算成新的业务模块。
INTERNAL_MODULES = (
    "placement_batch",
    "placement_line",
    "capacity_adjustment",
    "placement_todo",
)


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.active = ContextVar("workbench_transaction", default=None)
        self._init()

    def use(self, path) -> "Store":
        """切换到指定数据库文件，供测试隔离或独立实例使用。"""
        self.path = Path(path)
        self._init()
        return self

    def _init(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS domain_state (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )
            # 内部台账预置示例记录，否则首次 UPDATE 会落空。
            db.executemany(
                "INSERT OR IGNORE INTO domain_state VALUES (?,?)",
                [
                    (name, json.dumps(SEED_INTERNAL.get(name, []), ensure_ascii=False))
                    for name in INTERNAL_MODULES
                ],
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @staticmethod
    def _table(module):
        return "domain_state" if module in INTERNAL_MODULES else "modules"

    @contextmanager
    def edit(self, module):
        """单模块写事务，保留旧调用方式。"""
        with self.edit_many([module]):
            yield

    @contextmanager
    def edit_many(self, modules):
        """多模块写事务：入柜签收同时写古籍现行位置、库房容量与签收台账。

        BEGIN IMMEDIATE 在数据库层串行化签收与容量调整，保证容量校验和
        实际写入之间没有其他事务插入。
        """
        module_list = list(dict.fromkeys(modules))
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            records = {module: self.read(db, module) for module in module_list}
            token = self.active.set((db, records))
            try:
                yield
                for module, rows in records.items():
                    # 兼容历史库或首次出现的内部台账 key。
                    db.execute(
                        f"INSERT OR IGNORE INTO {self._table(module)} (name, records) VALUES (?,?)",
                        (module, "[]"),
                    )
                    db.execute(
                        f"UPDATE {self._table(module)} SET records=? WHERE name=?",
                        (json.dumps(rows, ensure_ascii=False), module),
                    )
            finally:
                self.active.reset(token)

    @classmethod
    def read(cls, db, module):
        row = db.execute(
            f"SELECT records FROM {cls._table(module)} WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        active = self.active.get()
        if active:
            db, records = active
            if module in records:
                return records[module]
            return self.read(db, module)
        with closing(self.connect()) as db:
            return self.read(db, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}


store = Store()
