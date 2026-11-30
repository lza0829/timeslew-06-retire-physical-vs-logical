"""夹具二：逻辑退役后再开新单/一切写口必须拒，且详情明确呈退役态。

断言：
  1. 退役后按原 id 读详情仍 200，retired=1 且带 retired_at（呈退役态，非可新开）；
  2. 所有写口对退役设备统一回 409「设备已退役，拒绝写入」，拒写码只有一种；
     - 开校时单（再开单）
     - 写戳
     - 登记漂移
     - PATCH 设备
     - 重复退役（同码族 409，独立 detail 防两套形态并行）
  3. 读侧不拒：列表、详情、旁读、对读、写戳列表、漂移列表仍可查（行保留）；
  4. 前端开单/写戳/漂移下拉已剔除退役设备（源码静态互证，退役设备无开单入口）。

运行：.venv/bin/python scripts/test_logical_retire_reopen_reject.py
"""
from __future__ import annotations
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
_TMP = tempfile.mkdtemp(prefix="timeslew-reject-")
os.environ["TIMESLEW_DB"] = os.path.join(_TMP, "t.db")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

fails: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"[{'PASS' if cond else 'FAIL'}] {name}{(' — ' + detail) if detail else ''}")
    if not cond:
        fails.append(name)


c = TestClient(app)
did = c.get("/api/设备").json()[0]["id"]
r = c.post(f"/api/设备/{did}/退役")
check("退役成功", r.status_code == 200)

# 读侧：退役态明确、行保留
g = c.get(f"/api/设备/{did}")
body = g.json()
check("原 id 再读 200（非 404）", g.status_code == 200)
check("详情呈退役态 retired=1", body.get("retired") == 1)
check("详情带退役时间", bool(body.get("retired_at")))
check("列表未藏行", any(d["id"] == did and d["retired"] == 1 for d in c.get("/api/设备").json()))
check("对读屏设备格保留", any(d["id"] == did for d in c.get("/api/对读").json()["设备"]))
check("旁读可用且标记退役", c.get(f"/api/设备/{did}/旁读").json()["退役"] is True)

# 写侧：统一 409 拒写码
cases = [
    ("再开校时单", lambda: c.post("/api/校时单", json={"device_id": did, "source_id": 1, "mode": "缓变"})),
    ("写戳", lambda: c.post("/api/写戳", json={"device_id": did})),
    ("登记漂移", lambda: c.post("/api/漂移", json={"device_id": did, "gap_ms": 10})),
    ("PATCH 设备", lambda: c.patch(f"/api/设备/{did}", json={"local_ms": 1})),
]
codes = set()
for label, call in cases:
    resp = call()
    codes.add((resp.status_code, resp.json().get("detail")))
    check(f"{label} -> 409 统一拒写", resp.status_code == 409 and resp.json()["detail"] == "设备已退役，拒绝写入")
check("四个写口拒写码完全同形（仅一种）", codes == {(409, "设备已退役，拒绝写入")}, str(codes))

# 重复退役：409 但语义独立，绝不允许第二次把形态改回/并行
d2 = c.post(f"/api/设备/{did}/退役")
check("重复退役 409 且形态不回摆", d2.status_code == 409 and c.get(f"/api/设备/{did}").json()["retired"] == 1)

# 不存在的 id：仍稳定 404，与退役 409 不混
check("物理不存在 id 稳定 404", c.get("/api/设备/9999").status_code == 404)
check("对不存在 id 开单 404（不伪装退役）", c.post("/api/校时单", json={"device_id": 9999, "source_id": 1, "mode": "缓变"}).status_code == 404)

# 前端静态互证：开单/写戳/漂移入口下拉剔除退役设备
root = os.path.join(os.path.dirname(__file__), "..", "frontend", "src", "pages")
for page in ("Syncs.jsx", "Stamps.jsx", "Drifts.jsx"):
    src = open(os.path.join(root, page), encoding="utf-8").read()
    check(f"{page} 写入口剔除退役设备", "d.retired !== 1" in src)
dev_src = open(os.path.join(root, "Devices.jsx"), encoding="utf-8").read()
check("设备详情卡显式渲染已退役徽标", "已退役" in dev_src and "retired" in dev_src)
check("退役设备按钮禁用（无可开单/退役入口）", dev_src.count("disabled={retired}") >= 2)

print(f"\n{'='*48}\n结果：{len(fails)} 项失败" if fails else "\n全部通过")
sys.exit(1 if fails else 0)
