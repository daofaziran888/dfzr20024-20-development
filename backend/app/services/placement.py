"""入柜安排领域服务：逐册候选层位、批量安排、按实物签收与容量调整。

数据模型（均为内部台账，不计入 20 个公开业务模块）：

- placement_batch：一次批量入柜安排，记录目标库房位置与经办管理员。
- placement_line：逐册入柜待办，保存候选层位、领取、实际签收位置与生效标记。
- capacity_adjustment：库房位置可用容量调整的历史，含调整结果与接续待办。
- placement_todo：由容量调整产生的接续待办（改配/重新安排）。
- placement_audit：实际位置、经办人、签收时刻等不可改写的事实记录。

关键约束：
1. 每册古籍最多只有一个“生效”入柜记录；转库时旧记录保留事实但置为非生效。
2. 同一层已签收入柜的册数不得超过该位置容量；容量调整不得低于已签收数。
3. 原本在别处的册，必须带交接确认与交接人签收后才改变现行位置。
4. 重复提交同一份清单或重复签收同一册，只返回原结果，不新增签收确认。
5. 容量调整不改写任何已签收事实，只对未签收的领取待办重算资格并生成接续待办。
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.store import store

REASSIGN_WINDOW = timedelta(hours=24)
WRITE_MODULES = [
    "book",
    "storage",
    "placement_batch",
    "placement_line",
    "capacity_adjustment",
    "placement_todo",
    "placement_audit",
]

LINE_OPEN = ("待领取", "已领取", "需改配")
LINE_RECEIVED = "已签收"


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def location_text(storage: dict[str, Any]) -> str:
    return f"{storage.get('库房编号', '')} {storage.get('架号', '')} {storage.get('层号', '')}层".strip()


def next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def int_capacity(storage: dict[str, Any]) -> int:
    try:
        return max(int(float(storage.get("容量") or 0)), 0)
    except (TypeError, ValueError):
        return 0


class PlacementService:
    # ---------- 查询 ----------

    def _storage(self, storage_id: int) -> dict[str, Any] | None:
        return next(
            (row for row in store.rows("storage") if int(row.get("id", 0)) == storage_id),
            None,
        )

    def _effective_lines(self) -> list[dict[str, Any]]:
        return [
            line for line in store.rows("placement_line")
            if line.get("状态") == LINE_RECEIVED and bool(line.get("生效"))
        ]

    def _received_count(self, storage_id: int, lines: list[dict[str, Any]] | None = None) -> int:
        if lines is None:
            lines = self._effective_lines()
        return sum(
            1 for line in lines
            if line.get("状态") == LINE_RECEIVED and line.get("生效")
            and int(line.get("实际库房位置ID") or line.get("候选库房位置ID") or 0) == storage_id
        )

    def location_summary(self, storage: dict[str, Any]) -> dict[str, Any]:
        storage_id = int(storage["id"])
        lines = store.rows("placement_line")
        received = self._received_count(storage_id, lines)
        open_lines = [
            line for line in lines
            if int(line.get("候选库房位置ID") or 0) == storage_id
            and line.get("状态") in LINE_OPEN
        ]
        claimed = sum(1 for line in open_lines if line.get("状态") == "已领取")
        capacity = int_capacity(storage)
        remaining = max(capacity - received, 0)
        return {
            "id": storage_id,
            "库房编号": storage.get("库房编号"),
            "架号": storage.get("架号"),
            "层号": storage.get("层号"),
            "容量": capacity,
            "已签收册数": received,
            "可用余量": remaining,
            "待入柜册数": len(open_lines),
            "已领取未签收": claimed,
            "位置": location_text(storage),
            "状态": storage.get("status"),
        }

    def list_locations(self) -> list[dict[str, Any]]:
        return [self.location_summary(row) for row in store.rows("storage")]

    def conflict_view(self) -> dict[str, Any]:
        """核对视图：库房余量、待入柜清单、接续待办与调整结果。"""
        lines = [
            line for line in store.rows("placement_line")
            if line.get("状态") != LINE_RECEIVED
        ]
        todos = [
            todo for todo in store.rows("placement_todo")
            if todo.get("状态") == "待处理"
        ]
        return {
            "locations": self.list_locations(),
            "未签收入柜待办": [
                {key: line.get(key) for key in (
                    "id", "batch_id", "清单编号", "馆藏编号", "书名", "候选层位",
                    "状态", "领取人", "剩余位置资格", "需改配", "需改配时间", "资格说明")}
                for line in lines
            ],
            "接续待办": todos,
            "容量调整": list(store.rows("capacity_adjustment")),
        }

    def location_view(self, storage_id: int) -> dict[str, Any] | None:
        """单个库房位置的明细：逐册现行位置、待办、调整历史与接续待办。"""
        storage = self._storage(storage_id)
        if storage is None:
            return None
        summary = self.location_summary(storage)
        lines = list(store.rows("placement_line"))
        batches = [
            batch for batch in store.rows("placement_batch")
            if int(batch.get("库房位置ID") or 0) == storage_id
        ]
        incoming = [
            line for line in lines if int(line.get("候选库房位置ID") or 0) == storage_id
        ]
        outgoing = [
            line for line in lines
            if line.get("原库房位置ID") is not None
            and int(line.get("原库房位置ID") or 0) == storage_id
            and line.get("状态") == LINE_RECEIVED and line.get("生效")
        ]
        adjustments = self.capacity_history(storage_id)
        todos = [
            todo for todo in store.rows("placement_todo")
            if int(todo.get("库房位置ID") or 0) == storage_id
        ]
        return {
            "位置": summary,
            "batches": batches,
            "待入柜": incoming,
            "已签收": [line for line in incoming
                       if line.get("状态") == LINE_RECEIVED and line.get("生效")],
            "已转出": outgoing,
            "容量调整": adjustments,
            "接续待办": todos,
            "实际位置回查": [
                line for line in incoming
                if line.get("状态") == LINE_RECEIVED
            ],
        }

    def list_batches(self) -> list[dict[str, Any]]:
        batches = [dict(row) for row in store.rows("placement_batch")]
        batches.sort(key=lambda row: int(row.get("id", 0)), reverse=True)
        for batch in batches:
            batch["摘要"] = self._summarize(batch["id"])
        return batches

    def _summarize(self, batch_id: int) -> dict[str, Any]:
        lines = [line for line in store.rows("placement_line") if int(line.get("batch_id", 0)) == batch_id]
        return {
            "总册数": len(lines),
            "已签收": sum(1 for line in lines
                  if line.get("状态") == LINE_RECEIVED and line.get("生效")),
            "已领取未签收": sum(1 for line in lines if line.get("状态") == "已领取"),
            "待领取": sum(1 for line in lines if line.get("状态") == "待领取"),
            "需改配": sum(1 for line in lines if line.get("需改配")),
        }

    def get_batch(self, batch_id: int) -> dict[str, Any] | None:
        batch = next(
            (row for row in store.rows("placement_batch") if int(row["id"]) == batch_id), None
        )
        if batch is None:
            return None
        stored_lines = [
            line for line in store.rows("placement_line")
            if int(line.get("batch_id", 0)) == batch_id
        ]
        stored_lines.sort(key=lambda row: int(row.get("id", 0)))
        remaining_by_storage = {
            location["id"]: location["可用余量"] for location in self.list_locations()
        }
        # 逐册视图用副本，避免把“候选余量”等展示字段写回持久台账。
        lines = []
        for stored in stored_lines:
            line = dict(stored)
            if line.get("状态") != LINE_RECEIVED:
                remaining = remaining_by_storage.get(
                    int(line.get("候选库房位置ID") or 0), 0)
                line["候选余量"] = remaining
                if line.get("需改配"):
                    line["剩余位置资格"] = "无"
                elif remaining > 0:
                    line["剩余位置资格"] = "有"
                else:
                    line["剩余位置资格"] = "无"
            lines.append(line)
        result = dict(batch)
        result["lines"] = lines
        result["摘要"] = self._summarize(batch_id)
        result["清单"] = self._manifest(batch, lines)
        return result

    def _manifest(self, batch: dict[str, Any], lines: list[dict[str, Any]]) -> dict[str, Any]:
        """入柜签收清单：逐册列出候选与实际位置，供实物交接核对。"""
        return {
            "清单编号": batch.get("清单编号"),
            "库房位置": batch.get("位置"),
            "管理员": batch.get("管理员"),
            "创建时间": batch.get("创建时间"),
            "逐册位置": [
                {
                    "古籍ID": line.get("book_id"),
                    "馆藏编号": line.get("馆藏编号"),
                    "书名": line.get("书名"),
                    "候选层位": line.get("候选层位"),
                    "实际位置": line.get("实际位置") or "未签收",
                    "状态": line.get("状态"),
                    "签收人": line.get("签收人") or "—",
                    "签收时间": line.get("签收时间") or "—",
                }
                for line in lines
            ],
        }

    def line(self, line_id: int) -> dict[str, Any] | None:
        return next(
            (row for row in store.rows("placement_line") if int(row["id"]) == line_id), None
        )

    def list_todos(self) -> list[dict[str, Any]]:
        todos = list(store.rows("placement_todo"))
        todos.sort(key=lambda row: int(row.get("id", 0)), reverse=True)
        return todos

    def list_audit(self) -> list[dict[str, Any]]:
        rows = list(store.rows("placement_audit"))
        rows.sort(key=lambda row: int(row.get("id", 0)), reverse=True)
        return rows

    # ---------- 批量安排 ----------

    def create_batch(self, payload: dict[str, Any]) -> dict[str, Any]:
        """选定库房位置与一批已确认古籍，生成逐册候选层位的入柜签收清单。"""
        request_key = str(payload.get("请求编号") or payload.get("request_key") or "").strip()
        storage_id = payload.get("库房位置ID", payload.get("storage_id"))
        try:
            storage_id = int(storage_id)
        except (TypeError, ValueError):
            return {"ok": False, "message": "请选择有效的库房位置"}
        book_ids = payload.get("book_ids") or payload.get("古籍ID列表") or []
        if not isinstance(book_ids, list) or not book_ids:
            return {"ok": False, "message": "请至少选择一册已确认古籍"}
        admin = str(payload.get("管理员") or payload.get("operator") or "库房管理员").strip()
        memo = str(payload.get("备注") or "").strip()
        with store.edit_many(WRITE_MODULES):
            books_rows = store.rows("book")
            # 幂等校验放在写事务内，避免同一请求编号并发提交时各建一张清单。
            if request_key:
                existing = next(
                    (row for row in store.rows("placement_batch")
                     if str(row.get("请求编号") or "") == request_key), None
                )
                if existing:
                    return {"ok": True, "idempotent": True,
                            "message": f"请求编号 {request_key} 已安排过，返回原入柜签收清单",
                            "batch": self.get_batch(int(existing["id"]))}
            storage = self._storage(storage_id)
            if storage is None:
                return {"ok": False, "message": f"库房位置 {storage_id} 不存在"}
            if storage.get("status") not in (None, "已确认"):
                return {"ok": False, "message": "库房位置尚未确认，不能安排入柜"}
            books = self._resolve_books(book_ids, books_rows)
            if isinstance(books, str):
                return {"ok": False, "message": books}
            batches = store.rows("placement_batch")
            lines_rows = store.rows("placement_line")
            batch_id = next_id(batches)
            serial = f"RC-{datetime.now():%Y%m%d}-{batch_id:04d}"
            batch = {
                "id": batch_id,
                "清单编号": serial,
                "状态": "待领取",
                "库房位置ID": storage_id,
                "库房编号": storage.get("库房编号"),
                "架号": storage.get("架号"),
                "层号": storage.get("层号"),
                "位置": location_text(storage),
                "容量": int_capacity(storage),
                "古籍数量": len(books),
                "管理员": admin,
                "创建时间": now_text(),
                "请求编号": request_key,
                "备注": memo,
            }
            batches.append(batch)
            current_locations = self._book_locations()
            for book in books:
                line_id = next_id(lines_rows)
                original = current_locations.get(int(book["id"]), {})
                line = {
                    "id": line_id,
                    "batch_id": batch_id,
                    "清单编号": serial,
                    "book_id": int(book["id"]),
                    "馆藏编号": book.get("馆藏编号"),
                    "书名": book.get("书名"),
                    "册数": book.get("册数"),
                    "候选库房位置ID": storage_id,
                    "候选库房位置": location_text(storage),
                    "候选层位": location_text(storage),
                    "候选库房编号": storage.get("库房编号"),
                    "候选架号": storage.get("架号"),
                    "候选层号": storage.get("层号"),
                    "原库房位置ID": original.get("库房位置ID"),
                    "原库房位置": original.get("位置") or "未在库",
                    "状态": "待领取",
                    "领取人": "",
                    "领取时间": "",
                    "签收人": "",
                    "签收时间": "",
                    "实际库房位置ID": None,
                    "实际位置": "",
                    "交接人": "",
                    "交接时间": "",
                    "生效": False,
                    "转出时间": "",
                    "剩余位置资格": "有",
                    "资格说明": "容量充足，可按实物签收",
                    "需改配": False,
                    "需改配时间": "",
                    "最近调整ID": None,
                    "备注": "",
                }
                lines_rows.append(line)
            batch["状态"] = "办理中"
            result = self.get_batch(batch_id)
        return {"ok": True, "idempotent": False,
                "message": f"已安排 {len(books)} 册入柜，生成入柜签收清单 {serial}",
                "batch": result}

    def _resolve_books(self, book_ids: list[Any],
                       rows: list[dict[str, Any]] | None = None) -> list[dict[str, Any]] | str:
        rows = rows if rows is not None else store.rows("book")
        by_id = {int(row["id"]): row for row in rows}
        by_code = {str(row.get("馆藏编号") or ""): row for row in rows}
        selected: list[dict[str, Any]] = []
        for raw in book_ids:
            book = None
            try:
                book = by_id.get(int(raw))
            except (TypeError, ValueError):
                book = by_code.get(str(raw))
            if book is None:
                return f"古籍 {raw} 不存在或已归档"
            if book.get("status") != "已确认":
                return f"古籍 {book.get('馆藏编号') or raw} 尚未确认，不能安排入柜"
            if book in selected:
                return f"古籍 {book.get('馆藏编号') or raw} 重复选择"
            selected.append(book)
        return selected

    def _book_locations(self) -> dict[int, dict[str, Any]]:
        """每册当前生效的物理位置，优先读取生效入柜记录。"""
        locations: dict[int, dict[str, Any]] = {}
        for line in self._effective_lines():
            book_id = int(line.get("book_id", 0))
            locations[book_id] = {
                "库房位置ID": int(line.get("实际库房位置ID") or line.get("候选库房位置ID") or 0),
                "库房编号": line.get("候选库房编号"),
                "架号": line.get("候选架号"),
                "层号": line.get("候选层号"),
                "位置": line.get("实际位置"),
                "签收人": line.get("签收人"),
                "签收时间": line.get("签收时间"),
                "清单编号": line.get("清单编号"),
                "line_id": line.get("id"),
            }
        for book in store.rows("book"):
            book_id = int(book["id"])
            if book_id in locations:
                continue
            if book.get("现行库房位置ID") or book.get("现行位置"):
                locations[book_id] = {
                    "库房位置ID": book.get("现行库房位置ID"),
                    "库房编号": book.get("现行库房编号"),
                    "架号": book.get("现行架号"),
                    "层号": book.get("现行层号"),
                    "位置": book.get("现行位置"),
                    "签收人": book.get("最近签收人"),
                    "签收时间": book.get("最近签收时间"),
                    "清单编号": book.get("入柜清单编号"),
                    "line_id": book.get("生效入柜记录ID"),
                }
        return locations

    # ---------- 领取 ----------

    def claim(self, batch_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        """批量领取入柜办理；已被他人领取的册不允许重复领取。"""
        operator = str(payload.get("领取人") or payload.get("operator") or "库房管理员").strip()
        raw_ids = payload.get("line_ids") or payload.get("book_ids") or payload.get("古籍ID列表")
        default_ids = [
            line["id"] for line in store.rows("placement_line")
            if int(line.get("batch_id", 0)) == batch_id and line.get("状态") == "待领取"
        ]
        messages: list[str] = []
        claimed: list[dict[str, Any]] = []
        conflicts: list[dict[str, Any]] = []
        result: dict[str, Any] | None = None
        with store.edit_many(WRITE_MODULES):
            batch = next(
                (row for row in store.rows("placement_batch")
                 if int(row["id"]) == int(batch_id)), None
            )
            if batch is None:
                return {"ok": False, "message": f"入柜安排 {batch_id} 不存在"}
            resolved = self._resolve_lines(batch_id, raw_ids if raw_ids is not None else default_ids)
            if isinstance(resolved, str):
                return {"ok": False, "message": resolved}
            for line in resolved:
                if line.get("状态") == LINE_RECEIVED:
                    messages.append(f"第 {line['id']} 册已签收，无需领取")
                    claimed.append(line)
                    continue
                if line.get("状态") == "已领取":
                    if line.get("领取人") == operator:
                        messages.append(f"第 {line['id']} 册已由 {operator} 领取")
                        claimed.append(line)
                    else:
                        conflicts.append(line)
                        messages.append(
                            f"第 {line['id']} 册已由 {line.get('领取人')} 领取，不能重复领取"
                        )
                    continue
                line["状态"] = "已领取"
                line["领取人"] = operator
                line["领取时间"] = now_text()
                claimed.append(line)
                messages.append(f"第 {line['id']} 册已领取，待实物签收")
            # 容量或他册签收可能已改变资格，即使本次没有新领取也重新核对。
            self.refresh_qualification(batch_id=batch_id)
            self._refresh_status(batch)
            for line in resolved:
                if line.get("需改配"):
                    messages.append(
                        f"第 {line['id']} 册剩余位置无实际入柜资格，须在 {line.get('需改配时间')} 前改配"
                    )
            result = self.get_batch(batch_id)
        ok = not conflicts and bool(claimed)
        return {"ok": ok, "message": "；".join(messages) or "没有可领取的入柜待办",
                "claimed_lines": claimed, "conflicts": conflicts, "batch": result}

    def _resolve_lines(self, batch_id: int, raw_ids: list[Any]) -> list[dict[str, Any]] | str:
        lines = [line for line in store.rows("placement_line")
                 if int(line.get("batch_id", 0)) == int(batch_id)]
        by_id = {int(line["id"]): line for line in lines}
        by_book = {int(line["book_id"]): line for line in lines}
        by_code = {str(line.get("馆藏编号") or ""): line for line in lines}
        selected: list[dict[str, Any]] = []
        for raw in raw_ids or []:
            line = None
            try:
                line = by_id.get(int(raw))
            except (TypeError, ValueError):
                line = by_code.get(str(raw))
            if line is None:
                try:
                    line = by_book.get(int(raw))
                except (TypeError, ValueError):
                    line = None
            if line is None:
                return f"入柜待办 {raw} 不属于安排 {batch_id}"
            if line not in selected:
                selected.append(line)
        if not selected:
            return "请选择要领取或签收的册"
        return selected

    def _refresh_status(self, batch: dict[str, Any]) -> None:
        summary = self._summarize(int(batch["id"]))
        batch["摘要"] = summary
        all_lines = [
            line for line in store.rows("placement_line")
            if int(line.get("batch_id", 0)) == int(batch["id"])
        ]
        if all(line.get("状态") == LINE_RECEIVED for line in all_lines):
            batch["状态"] = "已全部签收"
        elif summary["需改配"]:
            batch["状态"] = "需改配"
        elif summary["已签收"] or summary["已领取未签收"] or summary["待领取"]:
            batch["状态"] = "办理中"
        else:
            batch["状态"] = "待领取"

    # ---------- 签收 ----------

    def receive(self, line_id: int | None, payload: dict[str, Any]) -> dict[str, Any]:
        """按实物逐条签收。重复签收返回原结果，不新增入柜确认。"""
        batch_id = payload.get("batch_id")
        if line_id is None:
            if batch_id is None:
                return {"ok": False, "message": "缺少入柜安排或入柜待办标识"}
            raw_ids = payload.get("line_ids") or payload.get("book_ids") or payload.get("古籍ID列表")
            if raw_ids is None and payload.get("line_id") is not None:
                raw_ids = [payload.get("line_id")]
            if raw_ids is None and payload.get("book_id") is not None:
                raw_ids = [payload.get("book_id")]
            if raw_ids is None and payload.get("馆藏编号") is not None:
                raw_ids = [payload.get("馆藏编号")]
            if raw_ids is None:
                return {"ok": False, "message": "请指定要签收的册"}
            resolved = self._resolve_lines(int(batch_id), raw_ids)
            if isinstance(resolved, str):
                return {"ok": False, "message": resolved}
            if len(resolved) != 1:
                return {"ok": False, "message": "逐册签收一次只能确认一册，请按实物逐条签收"}
            line_id = int(resolved[0]["id"])

        receiver = str(payload.get("签收人") or payload.get("operator") or "库房管理员").strip()
        handover_by = str(payload.get("交接人") or "").strip()
        handover_done = bool(payload.get("交接确认") or payload.get("handover") or handover_by)
        actual_text = str(payload.get("实际位置") or "").strip()

        with store.edit_many(WRITE_MODULES):
            line = self.line(int(line_id))
            if line is None:
                return {"ok": False, "message": f"入柜待办 {line_id} 不存在"}
            batch = next(
                (row for row in store.rows("placement_batch")
                 if int(row["id"]) == int(line.get("batch_id", 0))), None
            )
            if batch is None:
                return {"ok": False, "message": "入柜安排不存在"}
            if line.get("状态") == LINE_RECEIVED:
                return {"ok": True, "idempotent": True,
                        "message": (f"第 {line['id']} 册已于 {line.get('签收时间')} "
                                    f"由 {line.get('签收人')} 签收，未重复入柜确认"),
                        "line": line, "batch": self.get_batch(int(batch["id"]))}

            storage = self._storage(int(line.get("候选库房位置ID") or 0))
            if storage is None:
                return {"ok": False, "message": "候选库房位置已不存在，请改配"}
            books = store.rows("book")
            book = next((row for row in books if int(row["id"]) == int(line["book_id"])), None)
            if book is None:
                return {"ok": False, "message": "古籍登记不存在，不能签收入柜"}

            # 每册只有一个生效位置：若已在别处生效，必须先完成交接。
            lines = store.rows("placement_line")
            effective = [
                other for other in lines
                if int(other.get("book_id", 0)) == int(line["book_id"])
                and other.get("状态") == LINE_RECEIVED and other.get("生效")
                and int(other.get("id", 0)) != int(line["id"])
            ]
            target_id = int(line.get("候选库房位置ID") or 0)
            previous = effective[0] if effective else None
            current = self._book_locations().get(int(line["book_id"]))
            previous_location_id = None
            previous_text = ""
            if previous:
                previous_location_id = int(
                    previous.get("实际库房位置ID") or previous.get("候选库房位置ID") or 0)
                previous_text = previous.get("实际位置") or line.get("原库房位置") or ""
            elif current and current.get("库房位置ID"):
                previous_location_id = int(current.get("库房位置ID") or 0)
                previous_text = current.get("位置") or ""
            if previous_location_id is not None and previous_location_id != target_id:
                # 原本位于其他库房的册，必须实际完成交接才能转移位置。
                if not handover_done:
                    return {"ok": False,
                            "message": (f"古籍 {line.get('馆藏编号')} 现行位于 {previous_text or previous_location_id}，"
                                        "须先由双方实际完成交接（提供交接人并确认交接）才能转移位置")}
            if previous_location_id == target_id and (
                    (current and current.get("line_id") not in (None, line.get("id")))
                    or effective):
                # 该书在本层已有生效入柜记录：另一条待办只作重复确认，不重复占容量。
                line["状态"] = LINE_RECEIVED
                line["签收人"] = current.get("签收人") or receiver
                line["签收时间"] = current.get("签收时间") or now_text()
                line["实际位置"] = current.get("位置") or location_text(storage)
                line["实际库房位置ID"] = target_id
                line["生效"] = False
                line["重复确认"] = True
                self._refresh_status(batch)
                return {"ok": True, "idempotent": True,
                        "message": f"第 {line['id']} 册已在该层生效，未新增入柜确认",
                        "line": line, "batch": self.get_batch(int(batch["id"]))}

            if line.get("需改配") or line.get("剩余位置资格") == "无":
                deadline = line.get("需改配时间") or "容量调整后"
                return {"ok": False,
                        "message": f"第 {line['id']} 册剩余位置无实际入柜资格，须在 {deadline} 前改配后再签收"}

            effective_lines = [
                other for other in lines
                if other.get("状态") == LINE_RECEIVED and other.get("生效")
            ]
            received = sum(
                1 for other in effective_lines
                if int(other.get("实际库房位置ID") or other.get("候选库房位置ID") or 0)
                == int(storage["id"])
            )
            capacity = int_capacity(storage)
            if received >= capacity:
                # 实时复核容量，防止领取后余量被调整或被他册占用。
                self._mark_no_qualification(line, "签收时该层余量已用尽", None)
                self.refresh_qualification(storage_id=int(storage["id"]))
                self._refresh_status(batch)
                return {"ok": False,
                        "message": (f"{location_text(storage)} 已签收 {received} 册，达到容量 {capacity}，"
                                    f"第 {line['id']} 册不能入柜，已转改配待办"),
                        "line": line, "batch": self.get_batch(int(batch["id"]))}

            handle_time = now_text()
            line["状态"] = LINE_RECEIVED
            line["签收人"] = receiver
            line["签收时间"] = handle_time
            line["实际库房位置ID"] = int(storage["id"])
            line["实际位置"] = actual_text or location_text(storage)
            line["实际位置说明"] = actual_text or ""
            line["实际库房编号"] = storage.get("库房编号")
            line["实际架号"] = storage.get("架号")
            line["实际层号"] = storage.get("层号")
            line["生效"] = True
            line["剩余位置资格"] = "已签收"
            line["资格说明"] = "已完成实物签收"
            line["需改配"] = False
            if handover_done:
                line["交接人"] = handover_by or receiver
                line["交接时间"] = handle_time
            # 旧生效记录保留事实，但不再作为现行位置，也不占新层容量。
            for previous in effective:
                previous["生效"] = False
                previous["转出时间"] = handle_time
                previous["转出到位置"] = location_text(storage)

            # 真正写入古籍登记中的现行物理位置。
            book["现行库房位置ID"] = int(storage["id"])
            book["现行库房编号"] = storage.get("库房编号")
            book["现行架号"] = storage.get("架号")
            book["现行层号"] = storage.get("层号")
            book["现行库房位置"] = location_text(storage)
            book["现行位置"] = line["实际位置"]
            book["最近签收人"] = receiver
            book["最近签收时间"] = handle_time
            book["入柜清单编号"] = line.get("清单编号")
            book["生效入柜记录ID"] = line["id"]

            self._audit({
                "类型": "入柜签收",
                "清单编号": line.get("清单编号"),
                "古籍ID": line.get("book_id"),
                "馆藏编号": line.get("馆藏编号"),
                "书名": line.get("书名"),
                "库房位置ID": int(storage["id"]),
                "实际位置": line["实际位置"],
                "签收人": receiver,
                "交接人": line.get("交接人") or "",
                "签收时间": handle_time,
                "原库房位置": line.get("原库房位置"),
            })
            # 签收占了余量，重新核对同批或同层的领取待办资格。
            self.refresh_qualification(storage_id=int(storage["id"]), exclude_line_id=int(line["id"]))
            self._refresh_status(batch)
            result = self.get_batch(int(batch["id"]))
        return {"ok": True, "idempotent": False,
                "message": f"第 {line['id']} 册已由 {receiver} 在 {line['实际位置']} 签收入柜",
                "line": line, "batch": result}

    def _mark_no_qualification(self, line: dict[str, Any], reason: str,
                               adjustment: dict[str, Any] | None, deadline: str | None = None) -> None:
        when = deadline or (adjustment or {}).get("改配截止") or (
            datetime.now() + REASSIGN_WINDOW).strftime("%Y-%m-%d %H:%M:%S")
        line["剩余位置资格"] = "无"
        line["资格说明"] = reason
        line["需改配"] = True
        line["需改配时间"] = when
        if adjustment:
            line["最近调整ID"] = adjustment.get("id")

    # ---------- 容量调整 ----------

    def adjust_capacity(self, storage_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        """调整某一层的可用余量。已签收事实不改写，只重算未签收待办资格。"""
        if self._storage(storage_id) is None:
            return {"ok": False, "message": f"库房位置 {storage_id} 不存在"}
        admin = str(payload.get("管理员") or payload.get("operator") or "库房管理员").strip()
        if not any(payload.get(key) is not None for key in ("新容量", "调整量", "容量")):
            return {"ok": False, "message": "请提供新容量或调整量"}

        with store.edit_many(WRITE_MODULES):
            storage = self._storage(storage_id)
            lines = store.rows("placement_line")
            try:
                if payload.get("新容量") is not None:
                    new_capacity = int(float(payload.get("新容量")))
                elif payload.get("调整量") is not None:
                    new_capacity = int_capacity(storage) + int(float(payload.get("调整量")))
                else:
                    new_capacity = int(float(payload.get("容量")))
            except (TypeError, ValueError):
                return {"ok": False, "message": "容量必须是有效数字"}
            if new_capacity < 0:
                return {"ok": False, "message": "容量不能为负数"}
            received = self._received_count(storage_id, lines)
            if new_capacity < received:
                return {"ok": False,
                        "message": (f"该层已签收 {received} 册，容量不能调到 {new_capacity}；"
                                    "已入柜事实不可改写")}
            old_capacity = int_capacity(storage)
            adjustment_id = next_id(store.rows("capacity_adjustment"))
            deadline = (datetime.now() + REASSIGN_WINDOW).strftime("%Y-%m-%d %H:%M:%S")
            adjustment = {
                "id": adjustment_id,
                "库房位置ID": storage_id,
                "位置": location_text(storage),
                "原容量": old_capacity,
                "新容量": new_capacity,
                "调整量": new_capacity - old_capacity,
                "调整后余量": new_capacity - received,
                "已签收册数": received,
                "管理员": admin,
                "时间": now_text(),
                "改配截止": deadline,
                "备注": str(payload.get("备注") or ""),
                "结果": "",
                "接续待办": [],
            }
            storage["容量"] = new_capacity
            todos = store.rows("placement_todo")
            affected = self.refresh_qualification(
                storage_id=storage_id, adjustment=adjustment, todos=todos)
            adjustment["接续待办"] = [todo["id"] for todo in affected if todo]
            adjustment["受影响册数"] = len(affected)
            adjustment["结果"] = self._adjustment_result(
                old_capacity, new_capacity, received, affected)
            store.rows("capacity_adjustment").append(adjustment)
            self._audit({
                "类型": "容量调整",
                "库房位置ID": storage_id,
                "实际位置": location_text(storage),
                "原容量": old_capacity,
                "新容量": new_capacity,
                "已签收册数": received,
                "经办人": admin,
                "时间": adjustment["时间"],
                "结果": adjustment["结果"],
            })
            for batch in store.rows("placement_batch"):
                if int(batch.get("库房位置ID") or 0) == storage_id:
                    self._refresh_status(batch)
        return {"ok": True, "message": f"{location_text(storage)} 容量已由 {old_capacity} 调整为 {new_capacity}",
                "adjustment": adjustment, "受影响待办": [todo for todo in affected if todo],
                "位置": self.location_summary(storage)}

    def _adjustment_result(self, old: int, new: int, received: int,
                           affected: list[dict[str, Any]]) -> str:
        remaining = new - received
        if not affected:
            return f"容量 {old}→{new}，已签收 {received} 册，剩余 {remaining} 个位置，全部待办保持资格"
        return (f"容量 {old}→{new}，已签收 {received} 册，剩余 {remaining} 个位置；"
                f"{len(affected)} 册原领取待办失去实际入柜资格，已生成接续改配待办")

    def refresh_qualification(self, *, storage_id: int | None = None,
                              batch_id: int | None = None,
                              adjustment: dict[str, Any] | None = None,
                              todos: list[dict[str, Any]] | None = None,
                              exclude_line_id: int | None = None) -> list[dict[str, Any]]:
        """按当前容量重算未签收待办的剩余位置资格，必要时生成接续待办。

        已领取的册按领取时间优先占位；容量不足时后领取的册标记“剩余位置无资格”。
        """
        lines = store.rows("placement_line")
        targets = []
        for line in lines:
            if line.get("状态") == LINE_RECEIVED:
                continue
            if line.get("状态") not in LINE_OPEN:
                continue
            if exclude_line_id is not None and int(line.get("id", 0)) == int(exclude_line_id):
                continue
            if storage_id is not None and int(line.get("候选库房位置ID") or 0) != int(storage_id):
                continue
            if batch_id is not None and int(line.get("batch_id") or 0) != int(batch_id):
                continue
            targets.append(line)
        by_storage: dict[int, list[dict[str, Any]]] = {}
        for line in targets:
            by_storage.setdefault(int(line.get("候选库房位置ID") or 0), []).append(line)
        created: list[dict[str, Any]] = []
        todo_rows = todos if todos is not None else store.rows("placement_todo")
        for sid, group in by_storage.items():
            storage = self._storage(sid)
            if storage is None:
                continue
            received = self._received_count(sid, lines)
            remaining = max(int_capacity(storage) - received, 0)
            # 已领取的册按领取时间优先占位；已领取后才被判改配的册
            # （仍有领取人）继续占住原顺位，只有真正让位后才释放。
            claimed = sorted(
                [line for line in group
                 if line.get("状态") == "已领取"
                 or (line.get("需改配") and line.get("领取人"))],
                key=lambda row: (str(row.get("领取时间") or "9999"), int(row.get("id", 0))),
            )
            qualified_claimed = claimed[:remaining]
            unqualified_claimed = claimed[remaining:]
            free_after_claimed = max(remaining - len(qualified_claimed), 0)
            for line in qualified_claimed:
                self._restore_qualification(line, sid, "剩余位置可实际入柜，可按实物签收")
                self._resolve_todos(line, todo_rows, "容量调整后已恢复入柜资格")
            for line in unqualified_claimed:
                reason = f"该层剩余 {max(remaining, 0)} 个位置，已被先领取的册占用，须改配"
                self._mark_no_qualification(line, reason, adjustment)
                created.append(self._upsert_todo(line, reason, todo_rows))
            pending = [line for line in group if line.get("状态") == "待领取"]
            for index, line in enumerate(pending):
                if index < free_after_claimed:
                    self._restore_qualification(line, sid, "剩余位置尚可安排，可领取后签收")
                    self._resolve_todos(line, todo_rows, "容量调整后已恢复入柜资格")
                else:
                    reason = f"该层剩余 {max(remaining, 0)} 个位置，待领取册已无实际入柜资格"
                    self._mark_no_qualification(line, reason, adjustment)
                    created.append(self._upsert_todo(line, reason, todo_rows))
        return [todo for todo in created if todo]

    def _restore_qualification(self, line: dict[str, Any], storage_id: int, reason: str) -> None:
        if line.get("状态") == "需改配":
            line["状态"] = "已领取" if line.get("领取人") else "待领取"
        line["剩余位置资格"] = "有"
        line["资格说明"] = reason
        line["需改配"] = False
        line["需改配时间"] = ""

    def _upsert_todo(self, line: dict[str, Any], reason: str,
                     todo_rows: list[dict[str, Any]]) -> dict[str, Any] | None:
        existing = next(
            (todo for todo in todo_rows
             if int(todo.get("line_id") or 0) == int(line.get("id", 0))
             and todo.get("状态") == "待处理"), None
        )
        if existing:
            existing.update({
                "剩余位置资格": "无",
                "原因": reason,
                "需改配时间": line.get("需改配时间"),
                "更新人": line.get("领取人") or "系统",
                "更新时间": now_text(),
            })
            return existing
        todo = {
            "id": next_id(todo_rows),
            "类型": "改配待办",
            "状态": "待处理",
            "line_id": line.get("id"),
            "batch_id": line.get("batch_id"),
            "清单编号": line.get("清单编号"),
            "古籍ID": line.get("book_id"),
            "馆藏编号": line.get("馆藏编号"),
            "书名": line.get("书名"),
            "库房位置ID": line.get("候选库房位置ID"),
            "位置": line.get("候选库房位置"),
            "原领取人": line.get("领取人") or "—",
            "剩余位置资格": "无",
            "原因": reason,
            "需改配时间": line.get("需改配时间"),
            "创建时间": now_text(),
        }
        todo_rows.append(todo)
        return todo

    def _resolve_todos(self, line: dict[str, Any], todo_rows: list[dict[str, Any]],
                       reason: str) -> None:
        for todo in todo_rows:
            if (int(todo.get("line_id") or 0) == int(line.get("id", 0))
                    and todo.get("状态") == "待处理"):
                todo["状态"] = "已恢复"
                todo["处理结果"] = reason
                todo["完成时间"] = now_text()

    def _audit(self, payload: dict[str, Any]) -> dict[str, Any]:
        rows = store.rows("placement_audit")
        entry = {"id": next_id(rows), **payload}
        rows.append(entry)
        return entry

    # ---------- 清单重试 ----------

    def resume(self, batch_id: int) -> dict[str, Any]:
        """断线重试：返回原清单与逐册结果，不新增任何入柜确认。"""
        batch = self.get_batch(batch_id)
        if batch is None:
            return {"ok": False, "message": f"入柜安排 {batch_id} 不存在"}
        received = batch["摘要"]["已签收"]
        pending = batch["摘要"]["总册数"] - received
        return {"ok": True, "idempotent": True, "created_confirmations": 0,
                "message": (f"返回原入柜签收清单 {batch.get('清单编号')}："
                            f"已签收 {received} 册，待办 {pending} 册；未新增入柜确认"),
                "batch": batch}

    # ---------- 古籍入柜视图 ----------

    def book_placements(self) -> dict[str, Any]:
        """古籍登记页使用的逐册现行位置与签收信息。"""
        locations = self._book_locations()
        books = store.rows("book")
        items = []
        for book in books:
            loc = locations.get(int(book["id"]), {})
            items.append({
                "id": book["id"],
                "馆藏编号": book.get("馆藏编号"),
                "书名": book.get("书名"),
                "status": book.get("status"),
                "现行位置": loc.get("位置") or book.get("现行位置") or "未入柜",
                "库房位置ID": loc.get("库房位置ID"),
                "库房编号": loc.get("库房编号") or book.get("现行库房编号"),
                "架号": loc.get("架号") or book.get("现行架号"),
                "层号": loc.get("层号") or book.get("现行层号"),
                "签收人": loc.get("签收人") or book.get("最近签收人"),
                "签收时间": loc.get("签收时间") or book.get("最近签收时间"),
                "清单编号": loc.get("清单编号") or book.get("入柜清单编号"),
                "生效入柜记录ID": loc.get("line_id") or book.get("生效入柜记录ID"),
            })
        return {"items": items, "total": len(items)}

    def capacity_history(self, storage_id: int) -> list[dict[str, Any]]:
        """某层的容量调整历史，含调整结果和由此产生的接续待办编号。"""
        rows = [
            row for row in store.rows("capacity_adjustment")
            if int(row.get("库房位置ID") or 0) == storage_id
        ]
        rows.sort(key=lambda row: int(row.get("id", 0)), reverse=True)
        return rows
