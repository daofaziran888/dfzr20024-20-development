"""入柜安排关键业务测试：逐册位置、容量、交接与幂等重试。"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_DB", str(tmp_path / "placement.sqlite3"))
    # 切换到独立数据库文件，使测试互不污染运行库。
    from app.store import store
    original = store.path
    store.use(tmp_path / "placement.sqlite3")
    from app.main import app
    try:
        yield TestClient(app)
    finally:
        store.use(original)


def confirm_book(client, title: str) -> int:
    resp = client.post("/api/book", json={
        "values": {"书名": title, "著者": "测试", "版本年代": "明刻本"}
    })
    book_id = resp.json()["entry"]["id"]
    client.post(f"/api/book/{book_id}/actions", json={"action": "提交确认"})
    client.post(f"/api/book/{book_id}/actions", json={"action": "提交古籍"})
    return book_id


def k1_location(client) -> dict:
    return next(item for item in client.get("/api/placement/locations").json()["items"]
                if item["id"] == 1)


def new_book(client, title: str) -> tuple[int, str]:
    book_id = confirm_book(client, title)
    code = next(item["馆藏编号"] for item in client.get("/api/book?size=200").json()["items"]
                if item["id"] == book_id)
    return book_id, code


def test_seed_location_capacity_and_partial_manifest(client):
    """K1架A层容量2，示例清单已签收1册、尚有1册已领取未签收。"""
    location = k1_location(client)
    assert (location["位置"], location["容量"], location["已签收册数"], location["可用余量"]) == (
        "K001 A-3 2层", 2, 1, 1)
    batch = client.get("/api/placement/batches/1").json()
    assert batch["摘要"]["已签收"] == 1
    assert batch["摘要"]["已领取未签收"] == 1
    # 未签收册不显示成已入柜；签收册逐册列出实际位置。
    positions = {row["馆藏编号"]: row["实际位置"] for row in batch["清单"]["逐册位置"]}
    assert positions["BK-0001"] == "K001 A-3 2层"
    assert positions["BK-0002"] == "未签收"
    book = next(item for item in client.get("/api/placement/books").json()["items"]
                if item["馆藏编号"] == "BK-0001")
    assert book["现行位置"] == "K001 A-3 2层"
    assert book["签收人"] == "甲管理员"


def test_arrange_three_books_into_two_slots_and_adjust_capacity(client):
    """3册安排进余量2的层：签收1册后另一管理员调低余量，另2册生成接续待办。"""
    ids = []
    for index in range(3):
        book_id, _ = new_book(client, f"批量入柜测试·{index}")
        ids.append(book_id)
    created = client.post("/api/placement/batches", json={
        "库房位置ID": 2, "book_ids": ids, "管理员": "甲管理员", "请求编号": "T-ARRANGE-1",
    }).json()
    assert created["ok"] is True
    batch = created["batch"]
    assert batch["摘要"]["总册数"] == 3
    assert {row["候选层位"] for row in batch["清单"]["逐册位置"]} == {"K002 B-1 1层"}

    line_ids = [line["id"] for line in batch["lines"]]
    claimed = client.post(f"/api/placement/batches/{batch['id']}/claim", json={
        "line_ids": line_ids, "领取人": "甲管理员",
    }).json()
    assert claimed["ok"] is True

    first = line_ids[0]
    received = client.post(f"/api/placement/batches/{batch['id']}/lines/{first}/receive",
                           json={"签收人": "甲管理员"}).json()
    assert received["ok"] is True
    # 重复签收同一册不新增入柜确认。
    audit_before = len(client.get("/api/placement/audit").json()["items"])
    again = client.post(f"/api/placement/batches/{batch['id']}/lines/{first}/receive",
                        json={"签收人": "甲管理员"}).json()
    assert again["ok"] is True and again["idempotent"] is True
    assert "未重复入柜确认" in again["message"]
    assert len(client.get("/api/placement/audit").json()["items"]) == audit_before

    # 另一管理员同时调整该层可用余量：2 -> 1，已签收事实不变。
    adjusted = client.post("/api/placement/locations/2/capacity",
                           json={"新容量": 1, "管理员": "乙管理员"}).json()
    assert adjusted["ok"] is True
    assert adjusted["adjustment"]["已签收册数"] == 1
    assert adjusted["adjustment"]["调整后余量"] == 0
    assert len(adjusted["adjustment"]["接续待办"]) == 2

    batch_after = client.get(f"/api/placement/batches/{batch['id']}").json()
    lines = {line["id"]: line for line in batch_after["lines"]}
    assert lines[first]["实际位置"] == "K002 B-1 1层"
    assert lines[first]["生效"] is True
    for line_id in line_ids[1:]:
        assert lines[line_id]["剩余位置资格"] == "无"
        assert lines[line_id]["需改配"] is True
        assert lines[line_id]["状态"] == "已领取"
        assert lines[line_id]["需改配时间"]

    # 无资格册不能签收，也不能算成已入柜。
    refused = client.post(f"/api/placement/batches/{batch['id']}/lines/{line_ids[1]}/receive",
                          json={"签收人": "甲管理员"}).json()
    assert refused["ok"] is False
    assert "无实际入柜资格" in refused["message"]
    summary = client.get(f"/api/placement/batches/{batch['id']}").json()["摘要"]
    assert summary["已签收"] == 1
    assert summary["需改配"] == 2

    todos = client.get("/api/placement/todos").json()["items"]
    assert {todo["馆藏编号"] for todo in todos} == {
        line["馆藏编号"] for line in batch_after["lines"] if line["需改配"]}
    assert all(todo["剩余位置资格"] == "无" for todo in todos)

    # 另一个管理员可以核对调整结果与接续待办。
    history = client.get("/api/placement/locations/2/capacity").json()["items"]
    assert history[0]["管理员"] == "乙管理员"
    assert "接续改配待办" in history[0]["结果"]


def test_same_layer_capacity_never_exceeded(client):
    """同层已签收册数不能超过容量；容量不得调到已签收数以下。"""
    location = k1_location(client)
    assert location["已签收册数"] == 1
    rejected = client.post("/api/placement/locations/1/capacity",
                           json={"新容量": 0, "管理员": "乙管理员"}).json()
    assert rejected["ok"] is False
    assert "已入柜事实不可改写" in rejected["message"]
    assert k1_location(client)["容量"] == 2

    # 剩余1个位置：先领取的册签收后，剩余位置被耗尽，另一册实时复核失败。
    first, _ = new_book(client, "余量复核·甲")
    second, _ = new_book(client, "余量复核·乙")
    created = client.post("/api/placement/batches", json={
        "库房位置ID": 1, "book_ids": [first, second], "管理员": "丙管理员",
    }).json()["batch"]
    line_ids = [line["id"] for line in created["lines"]]
    client.post(f"/api/placement/batches/{created['id']}/claim",
                json={"line_ids": line_ids, "领取人": "丙管理员"})
    ok = client.post(f"/api/placement/batches/{created['id']}/lines/{line_ids[0]}/receive",
                     json={"签收人": "丙管理员"}).json()
    assert ok["ok"] is True
    no_room = client.post(f"/api/placement/batches/{created['id']}/lines/{line_ids[1]}/receive",
                          json={"签收人": "丙管理员"}).json()
    assert no_room["ok"] is False
    assert k1_location(client)["已签收册数"] == 2
    assert k1_location(client)["可用余量"] == 0


def test_cross_warehouse_transfer_requires_handover(client):
    """位于其他库房的册，必须实际完成交接才能转移现行位置。"""
    book, code = new_book(client, "转库交接测试")
    target = client.post("/api/placement/batches", json={
        "库房位置ID": 2, "book_ids": [book], "管理员": "甲管理员",
    }).json()["batch"]
    line_id = target["lines"][0]["id"]
    client.post(f"/api/placement/batches/{target['id']}/claim",
                json={"line_ids": [line_id], "领取人": "甲管理员"})
    assert client.post(f"/api/placement/batches/{target['id']}/lines/{line_id}/receive",
                       json={"签收人": "甲管理员"}).json()["ok"] is True

    moved = client.post("/api/placement/batches", json={
        "库房位置ID": 1, "book_ids": [book], "管理员": "乙管理员",
    }).json()["batch"]
    move_line = moved["lines"][0]["id"]
    assert moved["lines"][0]["原库房位置"] == "K002 B-1 1层"
    client.post(f"/api/placement/batches/{moved['id']}/claim",
                json={"line_ids": [move_line], "领取人": "乙管理员"})
    blocked = client.post(f"/api/placement/batches/{moved['id']}/lines/{move_line}/receive",
                          json={"签收人": "乙管理员"}).json()
    assert blocked["ok"] is False
    assert "实际完成交接" in blocked["message"]

    accepted = client.post(f"/api/placement/batches/{moved['id']}/lines/{move_line}/receive",
                           json={"签收人": "乙管理员", "交接人": "甲管理员",
                                 "交接确认": True}).json()
    assert accepted["ok"] is True
    assert accepted["line"]["交接人"] == "甲管理员"
    # 每册只有一个生效位置，旧记录保留事实但不再生效。
    placements = {item["馆藏编号"]: item for item in
                  client.get("/api/placement/books").json()["items"]}
    assert placements[code]["现行位置"] == "K001 A-3 2层"
    assert k1_location(client)["已签收册数"] == 2
    old = next(line for line in client.get(f"/api/placement/batches/{target['id']}").json()["lines"]
               if line["id"] == line_id)
    assert old["生效"] is False
    assert old["实际位置"] == "K002 B-1 1层"
    assert old["转出到位置"] == "K001 A-3 2层"


def test_retry_returns_same_manifest_without_new_confirmations(client):
    """断线重试：沿用请求编号返回原清单，不新增入柜确认，也未签收册不算已入柜。"""
    book, _ = new_book(client, "断线重试测试")
    payload = {"库房位置ID": 2, "book_ids": [book], "管理员": "甲管理员",
               "请求编号": "T-RETRY-1"}
    first = client.post("/api/placement/batches", json=payload).json()
    again = client.post("/api/placement/batches", json=payload).json()
    assert again["idempotent"] is True
    assert again["batch"]["清单编号"] == first["batch"]["清单编号"]

    line_id = first["batch"]["lines"][0]["id"]
    client.post(f"/api/placement/batches/{first['batch']['id']}/claim",
                json={"line_ids": [line_id], "领取人": "甲管理员"})
    audit_before = len(client.get("/api/placement/audit").json()["items"])
    resumed = client.post(f"/api/placement/batches/{first['batch']['id']}/resume").json()
    assert resumed["created_confirmations"] == 0
    assert "未新增入柜确认" in resumed["message"]
    assert resumed["batch"]["摘要"]["已签收"] == 0
    assert len(client.get("/api/placement/audit").json()["items"]) == audit_before

    received = client.post(f"/api/placement/batches/{first['batch']['id']}/lines/{line_id}/receive",
                           json={"签收人": "甲管理员"}).json()
    assert received["ok"] is True
    resumed_after = client.post(f"/api/placement/batches/{first['batch']['id']}/resume").json()
    assert resumed_after["batch"]["摘要"]["已签收"] == 1
    assert resumed_after["created_confirmations"] == 0


def test_claim_conflict_and_qualification_restore(client):
    """他人已领取的册不能被重复领取；扩容后改配待办恢复资格。"""
    conflict = client.post("/api/placement/batches/1/claim",
                           json={"line_ids": [2], "领取人": "乙管理员"}).json()
    assert conflict["ok"] is False
    assert "不能重复领取" in conflict["message"]

    shrunk = client.post("/api/placement/locations/1/capacity",
                         json={"新容量": 1, "管理员": "乙管理员"}).json()
    assert shrunk["ok"] is True
    batch = client.get("/api/placement/batches/1").json()
    line = next(row for row in batch["lines"] if row["id"] == 2)
    assert line["剩余位置资格"] == "无" and line["需改配"] is True

    expanded = client.post("/api/placement/locations/1/capacity",
                           json={"新容量": 2, "管理员": "乙管理员"}).json()
    assert expanded["ok"] is True
    line = next(row for row in client.get("/api/placement/batches/1").json()["lines"]
                if row["id"] == 2)
    assert line["剩余位置资格"] == "有" and line["需改配"] is False
    todos = client.get("/api/placement/todos").json()["items"]
    assert all(todo["状态"] == "已恢复" for todo in todos)


def test_location_view_exposes_audit_and_adjustments(client):
    """库房位置明细可回查实际位置、经办人、签收时刻与容量调整。"""
    client.post("/api/placement/locations/1/capacity",
                json={"调整量": -1, "管理员": "乙管理员"})
    detail = client.get("/api/placement/locations/1").json()
    assert detail["位置"]["可用余量"] == 0
    assert detail["已签收"][0]["签收人"] == "甲管理员"
    assert detail["已签收"][0]["签收时间"] == "2026-12-01 10:05:00"
    assert detail["容量调整"][0]["调整量"] == -1
    audit = client.get("/api/placement/audit").json()["items"]
    assert audit[0]["类型"] == "容量调整"
    assert audit[0]["经办人"] == "乙管理员"
    # 示例签收的经办人与时刻也从签收台账回查得到。
    assert detail["已签收"][0]["领取人"] == "甲管理员"
