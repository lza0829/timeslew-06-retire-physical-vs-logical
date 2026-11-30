from __future__ import annotations
from datetime import datetime, timezone

from fastapi import HTTPException

# 退役态唯一拒写码：所有写口对退役设备一律 409，不允许 404/400/500 混用
RETIRED_STATUS = 409
RETIRED_DETAIL = "设备已退役，拒绝写入"


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def row_to_dict(row) -> dict:
    return dict(row) if row is not None else {}


def get_device_or_404(conn, device_id: int):
    """按原 id 取设备；物理不存在才 404。逻辑退役行仍可读到。"""
    row = conn.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()
    if not row:
        raise HTTPException(404, "设备不存在")
    return row


def ensure_device_writable(conn, device_id: int):
    """写口统一守卫：设备不存在 -> 404；已逻辑退役 -> 统一 409。"""
    row = get_device_or_404(conn, device_id)
    if row["retired"]:
        raise HTTPException(RETIRED_STATUS, RETIRED_DETAIL)
    return row


def device_projection(row) -> str:
    """对读屏 / 审计投影桶里设备行的唯一口径。"""
    flag = "/已退役" if row["retired"] else ""
    return f"{row['name']}:{row['local_ms']}/{row['sync_state']}{flag}"
