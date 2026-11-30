"""夹具三：点退役后按原 device id 再读 —— 两种口径对拍，断言实现只落一种形态。

题面锚点：退役后原 device id 再读形态只能有一种，再开单拒写码必须跟该形态。

对拍矩阵（期望 vs 实测）：
  物理删除口径（本系统明确不采用，作为反面对拍）：
      原 id 再读=404、列表少一行、对读设备格空、再开单应为 404、宿主旁读 404
  逻辑退役口径（本系统唯一实现）：
      原 id 再读=200 且 retired=1、列表行数不变、对读格保留呈退役、
      宿主旁读 200 且名不悬空、再开单 409（拒写码跟形态走，不是 404）

另做退役回执与详情读口的字段级对拍，以及审计行与再读结论同屏对齐。

运行：.venv/bin/python scripts/test_original_id_reread_diff.py
"""
from __future__ import annotations
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
_TMP = tempfile.mkdtemp(prefix="timeslew-reread-")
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
rows_before = len(c.get("/api/设备").json())

receipt = c.post(f"/api/设备/{did}/退役")
check("退役回执 200", receipt.status_code == 200)
receipt = receipt.json()

# —— 逻辑口径实测 ——
reread = c.get(f"/api/设备/{did}")
detail = reread.json()
check("【逻辑】原 id 再读 200", reread.status_code == 200)
check("【逻辑】再读呈退役态", detail["retired"] == 1 and bool(detail["retired_at"]))

# —— 物理口径反面对拍：一条都不许成立 ——
check("【反物理】再读不是 404", reread.status_code != 404)
check("【反物理】列表行数未减少（行保留）", len(c.get("/api/设备").json()) == rows_before)
align = c.get("/api/对读").json()
check("【反物理】对读设备格未清空", any(d["id"] == did for d in align["设备"]))
side = c.get(f"/api/设备/{did}/旁读")
check("【反物理】宿主旁读不是 404 且宿主名不悬空", side.status_code == 200 and side.json()["宿主名"] == detail["name"])

# —— 拒写码跟形态：逻辑形态 -> 409，绝不允许掉成物理口径的 404 ——
reopen = c.post("/api/校时单", json={"device_id": did, "source_id": 1, "mode": "缓变"})
check("拒写码跟逻辑形态走=409（非 404）", reopen.status_code == 409 and reopen.json()["detail"] == "设备已退役，拒绝写入")

# —— 退役回执对照详情读口：字段级同源对拍 ——
check("回执形态字段唯一标明逻辑退役", receipt["形态"] == "逻辑退役-行保留")
check("回执 device_id 与原 id 一致", receipt["device_id"] == did)
for key in ("id", "name", "retired", "retired_at", "local_ms", "sync_state"):
    check(f"回执.详情[{key}] == 详情读口[{key}]", receipt["详情"][key] == detail[key], f"{receipt['详情'][key]!r} vs {detail[key]!r}")

# —— 审计行与原 id 再读结论同屏对齐（对读桶里翻退役审计）——
audit = [x for x in align["投影桶"] if x["kind"] == "退役" and x["ref_id"] == did]
check("退役审计行存在且 ref_id=原 id", len(audit) >= 1)
check("审计投影含已退役结论，与再读同形", any("已退役" in x["projection"] for x in audit))

# —— 唯一 404 路径：物理不存在的 id，确认系统里再读形态没有第二套 ——
check("物理不存在 id 才 404（唯一 404 形态）", c.get("/api/设备/9999").status_code == 404)

print("\n对拍结论：实现仅命中「逻辑退役-行保留」一列，物理删除列零命中。")
print(f"{'='*48}\n结果：{len(fails)} 项失败" if fails else "\n全部通过")
sys.exit(1 if fails else 0)
