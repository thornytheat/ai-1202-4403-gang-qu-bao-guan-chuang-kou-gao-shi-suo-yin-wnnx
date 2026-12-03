# 值班操作

值台排班员可在终端用 `PYTHONPATH=src python3 -m quaybulletin demo --dirty` 复核登记册变更。

1. 查看 `initial` 下的业务结果及其版本。`changes.feed.rejected` 列出应退回的数据行。
2. 使用 `current.binding` 核对新目录、词典、限制和观测世代。`signals.reason` 告知某个建议所用的兜底来源。
3. 使用新的请求编号重试被版本变化拦下的回读。若需要恢复目录内容，先通过 `versions` 取当前世代，再用 `load restore` 提交恢复请求。
4. 用 `current.trip_advice.verdict` 复核这趟判定：`go` 必须来自带安全缓冲仍能办结的新鲜实测；`uncertain` 表示实测过期、无实测或余量不足，`risks` 给出原因，不要向经办员承诺一定能办。
5. 用 `current.details.signal_audit` 按柜台复盘 `adopted`（采信）、`suppressed`（同分钟被抑制的未核验短队）与 `rejected`（冲突、时钟倒挂、模式不符、过期）。拒收行带原始载荷，晚到更正不会改写旧回执。

`sample_data/working_register.json` 是值班开始时的登记。`sample_data/operational_changes.json` 给出来源重发、冲突条目、过期时段及迟到的观测。运行目录 `state/` 存放 SQLite 持久化数据。启用多进程查询时只共享数据库卷，避免运行中复制 WAL 文件。
