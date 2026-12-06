"""入柜安排路由：库房位置、批量安排、逐册签收、容量调整与回查。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException

from app.services.placement import PlacementService

router = APIRouter(prefix="/api/placement", tags=["入柜安排"])
service = PlacementService()


@router.get("/locations")
def list_locations() -> dict[str, Any]:
    """库房位置列表：容量、已签收、可用余量与待入柜册数。"""
    return {"items": service.list_locations()}


@router.post("/locations/{storage_id}/capacity")
def adjust_capacity(storage_id: int,
                    payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """调整某一层可用余量，返回调整结果与接续待办。"""
    return service.adjust_capacity(storage_id, payload)


@router.get("/locations/{storage_id}/capacity")
def list_capacity_adjustments(storage_id: int) -> dict[str, Any]:
    """查询某一层的容量调整历史，调整结果与接续待办一并返回。"""
    return {"items": service.capacity_history(storage_id)}


@router.get("/batches")
def list_batches() -> dict[str, Any]:
    """入柜安排清单。"""
    return {"items": service.list_batches()}


@router.post("/batches")
def create_batch(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """选定库房位置与一批已确认古籍，批量安排入柜。"""
    return service.create_batch(payload)


@router.get("/batches/{batch_id}")
def get_batch(batch_id: int) -> dict[str, Any]:
    """返回入柜签收清单：逐册候选层位、实际位置与签收结果。"""
    batch = service.get_batch(batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail=f"入柜安排 {batch_id} 不存在")
    return batch


@router.get("/batches/{batch_id}/manifest")
def get_manifest(batch_id: int) -> dict[str, Any]:
    """只返回逐册位置的入柜签收清单。"""
    batch = service.get_batch(batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail=f"入柜安排 {batch_id} 不存在")
    return batch["清单"]


@router.post("/batches/{batch_id}/claim")
def claim_lines(batch_id: int,
                payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """批量领取入柜办理；已被他人领取的册明确提示冲突。"""
    return service.claim(batch_id, payload)


@router.post("/batches/{batch_id}/resume")
def resume_batch(batch_id: int) -> dict[str, Any]:
    """断线重试：返回原清单与逐册结果，不新增入柜确认。"""
    return service.resume(batch_id)


@router.post("/batches/{batch_id}/lines/{line_id}/receive")
def receive_line(batch_id: int, line_id: int,
                 payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """按实物逐条签收。重复调用幂等，不新增入柜确认。"""
    line = service.line(line_id)
    if line is None or int(line.get("batch_id") or 0) != batch_id:
        raise HTTPException(status_code=404, detail=f"入柜待办 {line_id} 不属于安排 {batch_id}")
    return service.receive(line_id, payload)


@router.post("/lines/{line_id}/receive")
def receive_line_direct(line_id: int,
                        payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """按入柜待办编号直接签收（清单重试时使用）。"""
    return service.receive(line_id, payload)


@router.get("/conflicts")
def conflict_view() -> dict[str, Any]:
    """核对视图：待入柜清单与位置调整冲突、剩余位置资格与接续待办。"""
    return service.conflict_view()


@router.get("/locations/{storage_id}")
def location_detail(storage_id: int) -> dict[str, Any]:
    """单个库房位置的待办、签收事实与容量调整历史。"""
    view = service.location_view(storage_id)
    if view is None:
        raise HTTPException(status_code=404, detail=f"库房位置 {storage_id} 不存在")
    return view


@router.get("/books")
def list_book_placements() -> dict[str, Any]:
    """古籍登记页使用：逐册现行保存位置、签收人与签收时刻。"""
    return service.book_placements()


@router.get("/todos")
def list_todos() -> dict[str, Any]:
    """位置调整产生的接续待办。"""
    return {"items": service.list_todos()}


@router.get("/audit")
def list_audit() -> dict[str, Any]:
    """实际位置、经办人与签收时刻的不可改写回查记录。"""
    return {"items": service.list_audit()}
