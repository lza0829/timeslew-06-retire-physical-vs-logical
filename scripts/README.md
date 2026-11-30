# 退役形态验收脚本

本系统退役只实现**一种形态：逻辑退役（打标保留行）**，不做物理删除并行口径。

| 脚本 | 对应夹具 |
|---|---|
| `test_inflight_retire_closure.py` | 有在途单退役：同失败闭、收口后退役、宿主与戳旁读可核 |
| `test_logical_retire_reopen_reject.py` | 逻辑退役后再开/各写口统一 409 拒、详情呈退役态、前端入口剔除 |
| `test_original_id_reread_diff.py` | 点退役后原 id 再读：逻辑 vs 物理两口径对拍，断言只命中一列 |
| `test_retire_slew_interleave_rollback.py` | 退役与拧表交错、半截故障：脏册整体回到撤前 |

## 运行

```bash
/workspace/.venv/bin/python scripts/test_inflight_retire_closure.py
# 或一次全跑
for s in scripts/test_*.py; do /workspace/.venv/bin/python "$s" || break; done
```

每个脚本用独立临时库（`TIMESLEW_DB` 指向 tmp），互不污染；退出码 0 全过、1 有失败。

## 形态契约（唯一一套）

- 退役：`POST /api/设备/{id}/退役` -> 行保留，`retired=1, retired_at=<ts>`，同事务写退役审计行。
- 原 id 再读：`GET /api/设备/{id}` 退役后仍 **200** 且呈退役态；仅物理不存在才 **404**。
- 拒写码：退役设备命中任何写口（开单/写戳/漂移/PATCH）统一 **409「设备已退役，拒绝写入」**。
- 旁读：`GET /api/设备/{id}/旁读` 按 device_id 核宿主名、旧写戳、校时单、拨/拧表记录，不残留悬空名。
- 半截回滚：退役标记与审计同一事务，任一步失败整体 rollback 回到撤前。
