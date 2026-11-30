from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import (
    ensure_device_writable,
    get_device_or_404,
    now_iso,
    row_to_dict,
)

router = APIRouter(tags=["设备钟册"])


class DevicePatch(BaseModel):
    local_ms: int | None = None
    drift_ppm: int | None = None
    note: str | None = None


@router.get("/设备")
def list_devices():
    with db() as conn:
        # 逻辑退役：行保留，列表里仍在并带 retired 标记，由前端呈退役态，不许藏行
        rows = conn.execute("SELECT * FROM devices ORDER BY id").fetchall()
        return [row_to_dict(r) for r in rows]


@router.get("/设备/{device_id}")
def get_device(device_id: int):
    # 退役后按原 id 再读：物理不存在才 404；逻辑退役仍 200 且呈退役态
    with db() as conn:
        return row_to_dict(get_device_or_404(conn, device_id))


@router.patch("/设备/{device_id}")
def patch_device(device_id: int, body: DevicePatch):
    with db() as conn:
        row = ensure_device_writable(conn, device_id)
        local_ms = body.local_ms if body.local_ms is not None else row["local_ms"]
        drift_ppm = body.drift_ppm if body.drift_ppm is not None else row["drift_ppm"]
        note = body.note if body.note is not None else row["note"]
        conn.execute(
            "UPDATE devices SET local_ms=?, drift_ppm=?, note=? WHERE id=?",
            (local_ms, drift_ppm, note, device_id),
        )
        return row_to_dict(conn.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone())


@router.post("/设备/{device_id}/退役")
def retire_device(device_id: int):
    """逻辑退役：打标保留行。设备状态/在途/审计同事务，任一步失败整体回到撤前。"""
    with db() as conn:
        row = get_device_or_404(conn, device_id)
        if row["retired"]:
            # 退役态唯一：重复退役拒，不允许两套形态并行
            raise HTTPException(409, "设备已退役，拒绝重复退役")
        open_n = conn.execute(
            "SELECT COUNT(*) AS c FROM sync_tickets WHERE device_id=? AND status='在途'",
            (device_id,),
        ).fetchone()["c"]
        if open_n:
            # 有在途单：退役与在途归属必须同失败闭，拒绝且不打标
            raise HTTPException(409, "有在途校时单，拒绝退役")
        ts = now_iso()
        conn.execute(
            "UPDATE devices SET retired=1, retired_at=? WHERE id=?",
            (ts, device_id),
        )
        # 退役审计行：投影里带「已退役」，翻审计行时与原 id 再读结论同屏对齐
        conn.execute(
            "INSERT INTO align_bucket(kind, ref_id, projection, at) VALUES (?,?,?,?)",
            ("退役", device_id, f"设备{device_id}/{row['name']}/已退役", ts),
        )
        after = conn.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()
        # 回执字段与详情读口字段同源，可逐项对拍
        return {
            "结果": "已退役",
            "形态": "逻辑退役-行保留",
            "设备": after["name"],
            "device_id": after["id"],
            "retired": after["retired"],
            "retired_at": after["retired_at"],
            "详情": row_to_dict(after),
        }


@router.get("/设备/{device_id}/旁读")
def side_read_device(device_id: int):
    """按原 device_id 旁读宿主：设备行（含退役态）+ 其名下全部挂账。

    逻辑退役后宿主名仍在，不残留悬空 id；所有挂账可凭 device_id 复核归属。
    """
    with db() as conn:
        device = row_to_dict(get_device_or_404(conn, device_id))
        stamps = [
            row_to_dict(r)
            for r in conn.execute(
                "SELECT * FROM write_stamps WHERE device_id=? ORDER BY id DESC",
                (device_id,),
            ).fetchall()
        ]
        tickets = [
            row_to_dict(r)
            for r in conn.execute(
                "SELECT * FROM sync_tickets WHERE device_id=? ORDER BY id DESC",
                (device_id,),
            ).fetchall()
        ]
        drifts = [
            row_to_dict(r)
            for r in conn.execute(
                "SELECT * FROM drift_rows WHERE device_id=? ORDER BY id DESC",
                (device_id,),
            ).fetchall()
        ]
        step_runs = [
            row_to_dict(r)
            for r in conn.execute(
                """
                SELECT s.* FROM step_runs s
                JOIN sync_tickets t ON s.ticket_id = t.id
                WHERE t.device_id=? ORDER BY s.id DESC
                """,
                (device_id,),
            ).fetchall()
        ]
        slew_runs = [
            row_to_dict(r)
            for r in conn.execute(
                """
                SELECT w.* FROM slew_runs w
                JOIN sync_tickets t ON w.ticket_id = t.id
                WHERE t.device_id=? ORDER BY w.id DESC
                """,
                (device_id,),
            ).fetchall()
        ]
        return {
            "宿主": device,
            "宿主名": device["name"],
            "退役": bool(device["retired"]),
            "写戳": stamps,
            "校时单": tickets,
            "漂移": drifts,
            "拨表": step_runs,
            "拧表": slew_runs,
        }
