"""夹具四：退役与拧表交错、退役事务半截失败 —— 脏册必须整体回到撤前。

模拟方式：在 align_bucket 上挂触发器，让退役流程的「审计写入」阶段 ABORT，
制造「退役标记已写、审计半截」的交错故障。db() 上下文必须连带回滚设备标记。

断言：
  1. 半截失败后原 id 再读仍是非退役态（retired=0），观感回到撤前；
  2. 无半截审计行残留；
  3. 回退后设备仍可正常写（PATCH/拧表），未被脏标锁死；
  4. 同一时刻在途单的拧表记录不受退役故障影响（交错不串账）；
  5. 故障解除后重新退役成功，再读与再开拒写码同形（409）。

运行：.venv/bin/python scripts/test_retire_slew_interleave_rollback.py
"""
from __future__ import annotations
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
_TMP = tempfile.mkdtemp(prefix="timeslew-half-")
DBP = os.path.join(_TMP, "t.db")
os.environ["TIMESLEW_DB"] = DBP

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

fails: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"[{'PASS' if cond else 'FAIL'}] {name}{(' — ' + detail) if detail else ''}")
    if not cond:
        fails.append(name)


c = TestClient(app, raise_server_exceptions=False)
devs = c.get("/api/设备").json()
a, b = devs[0]["id"], devs[1]["id"]

# 设备 b 先开一张在途缓变单并拧几轮，作为交错背景账
t = c.post("/api/校时单", json={"device_id": b, "source_id": 1, "mode": "缓变"})
tid = t.json()["id"]
for _ in range(2):
    c.post(f"/api/拧表/{tid}", json={"apply_ms": 500})
slews_before = len(c.get("/api/拧表").json())

# 注入半截故障：退役审计写入即 ABORT
raw = sqlite3.connect(DBP, timeout=30)
raw.execute(
    "CREATE TRIGGER fail_retire_audit BEFORE INSERT ON align_bucket "
    "WHEN NEW.kind='退役' BEGIN SELECT RAISE(ABORT, '模拟退役与拧表交错半截失败'); END"
)
raw.commit()
raw.close()

before_a = c.get(f"/api/设备/{a}").json()
r = c.post(f"/api/设备/{a}/退役")
check("半截退役请求失败（500 为注入故障的预期外显）", r.status_code == 500)

# 核心：脏册回滚
after_a = c.get(f"/api/设备/{a}").json()
check("设备标记回到撤前 retired=0", after_a["retired"] == 0 and after_a["retired"] == before_a["retired"])
raw = sqlite3.connect(DBP, timeout=30)
left = raw.execute("SELECT COUNT(*) FROM align_bucket WHERE kind='退役' AND ref_id=?", (a,)).fetchone()[0]
raw.close()
check("无半截退役审计行残留", left == 0)

# 回退后未被锁死，写口仍正常
p = c.patch(f"/api/设备/{a}", json={"note": "半截回退后写入"})
check("回退后 PATCH 仍可用", p.status_code == 200 and p.json()["note"] == "半截回退后写入")

# 交错背景账：b 的在途单与拧表记录不受 a 退役故障影响
check("在途拧表记录不串账", len(c.get("/api/拧表").json()) == slews_before)
sl = c.post(f"/api/拧表/{tid}", json={"apply_ms": 500})
check("背景在途单仍可继续拧表", sl.status_code == 200)

# 故障解除后重新退役：一次成功，形态与拒写码同形
raw = sqlite3.connect(DBP, timeout=30)
raw.execute("DROP TRIGGER fail_retire_audit")
raw.commit()
raw.close()
r2 = c.post(f"/api/设备/{a}/退役")
check("故障解除后退役成功", r2.status_code == 200 and r2.json()["形态"] == "逻辑退役-行保留")
check("再读呈退役态", c.get(f"/api/设备/{a}").json()["retired"] == 1)
reopen = c.post("/api/校时单", json={"device_id": a, "source_id": 1, "mode": "缓变"})
check("再开单拒写码同形 409", reopen.status_code == 409 and reopen.json()["detail"] == "设备已退役，拒绝写入")

print(f"\n{'='*48}\n结果：{len(fails)} 项失败" if fails else "\n全部通过")
sys.exit(1 if fails else 0)
