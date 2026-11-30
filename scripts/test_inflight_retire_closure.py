"""夹具一：有在途校时单时退役 —— 物理/逻辑口径下的同失败闭。

形态裁决：本系统只实现「逻辑退役-行保留」一种形态，不存在物理删除并行口径。
本脚本断言：
  1. 设备有在途单时点退役 -> 409，设备行不打退役标（同失败闭，不产生半截脏册）；
  2. 拒退役不影响在途单继续拧表/收口（归属未被破坏）；
  3. 收口后再退役 -> 200，随后按原 id 旁读，宿主名与旧写戳/校时单/拧表记录全部可核；
  4. 退役后该设备再开单 -> 409 统一拒写码。

运行：.venv/bin/python scripts/test_inflight_retire_closure.py
"""
from __future__ import annotations
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
_TMP = tempfile.mkdtemp(prefix="timeslew-closure-")
os.environ["TIMESLEW_DB"] = os.path.join(_TMP, "t.db")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

fails: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"[{'PASS' if cond else 'FAIL'}] {name}{(' — ' + detail) if detail else ''}")
    if not cond:
        fails.append(name)


c = TestClient(app)
devs = c.get("/api/设备").json()
did = devs[1]["id"]  # 仓温探针-B

# 先写一条戳，作为退役后宿主旁读的锚点
c.post("/api/写戳", json={"device_id": did, "payload": "退役前戳"})

# 开在途单
t = c.post("/api/校时单", json={"device_id": did, "source_id": 1, "mode": "缓变"})
check("开在途单成功", t.status_code == 200)
tid = t.json()["id"]

# 在途时点退役：必须同失败闭
r = c.post(f"/api/设备/{did}/退役")
check("有在途单退役被拒 409", r.status_code == 409, r.json().get("detail", ""))
g = c.get(f"/api/设备/{did}").json()
check("拒退役后行未打标（同失败闭）", g["retired"] == 0)

# 在途归属未被误伤：拧表仍可推进
sl = c.post(f"/api/拧表/{tid}", json={"apply_ms": 500})
check("拒退役后在途单仍可拧表", sl.status_code == 200)

# 收口后退役成功
cl = c.post(f"/api/校时单/{tid}/收口")
check("在途单可收口", cl.status_code == 200)
r2 = c.post(f"/api/设备/{did}/退役")
check("收口后退役成功", r2.status_code == 200 and r2.json()["形态"] == "逻辑退役-行保留")

# 宿主旁读：旧写戳/校时单/拧表均挂在原宿主名下，不残留悬空
side = c.get(f"/api/设备/{did}/旁读").json()
check("旁读宿主名保留", side["宿主名"] == "仓温探针-B")
check("旧写戳可按 device_id 核宿主", len(side["写戳"]) == 1 and side["写戳"][0]["device_id"] == did)
check("校时单宿主旁读可核", len(side["校时单"]) == 1 and side["校时单"][0]["device_id"] == did)
check("拧表记录经宿主旁读可核", len(side["拧表"]) == 1)

# 退役后再开单：统一拒写码
reopen = c.post("/api/校时单", json={"device_id": did, "source_id": 1, "mode": "缓变"})
check("退役后再开单 409", reopen.status_code == 409 and reopen.json()["detail"] == "设备已退役，拒绝写入")

print(f"\n{'='*48}\n结果：{len(fails)} 项失败" if fails else "\n全部通过")
sys.exit(1 if fails else 0)
