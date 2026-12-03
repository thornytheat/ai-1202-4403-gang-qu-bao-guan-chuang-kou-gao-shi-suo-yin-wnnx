# 港区报关窗口告示索引接口约定

## 查询

请求使用 JSON 对象。`request_id` 在同一读者下唯一，完全相同的重试读取已签发回执。`subject` 关联同一次业务，`text` 是原始查询。`district`、`category` 可限制地区与单证类别，`desk_grade` 描述请求规格。`amount` 与 `limit` 为正整数。`from_request` 关联本读者同一业务的前序回执。

`at` 是 UTC Unix 秒，可省略。目录、词典和观测取当时版本。历史请求仍需通过现在的授权和禁令。目录条目、关闭令和有效期均使用 `[opens, closes)`。

## 目录与限制

一个目录条目由 `identifier`、`title`、`detail`、`source`、`district`、`category`、`tags`、`audience`、`opens`、`closes`、`capacity`、`desk_grade`、`quality`、`fallback`、`flags` 和 `partner` 给出。`sequence` 为来源端单调游标，`upsert` 替换条目，`withdraw` 保留游标并移出当前目录。`fallback` 的单位为 min，在没有可用观测时使用。符合申报级别，且窗口已经完成开台登记。

`POST /api/admin/stage` 使用 `draft, expected_generation, changes` 准备增量，`publish` 使用 `draft, effective_at` 签发，`restore` 使用 `target_generation, expected_generation, effective_at` 恢复旧内容并保留当前游标。相同编号和版本的相同操作可重试，提交到旧世代会得到 409。`restrictions` 用 `rules` 全量替换现行限制，包含 `kind, selector, subject, opens, closes, reason`。授权的 `subject` 为 `principal:role`，角色须出现在条目 `audience`。

## 检索与在线特征

主通道采用BM25L 长文修正，只统计可见且通过准入的目录。第二候选来源为 `dispatch_tags`。系统以 `weight / (rrf_floor + rank)` 合并两个通道，原始分数不跨通道直接比较。名次和平分按标识稳定打破。

`observations` 用 `rows` 追加 `queue_minutes`，包含 `identifier, field, sampled, received, schema, unit, value, origin`。`lexicon` 用 `entries` 提交 `source, target, priority, scope`。两者均带 `expected_generation` 与 `effective_at`。第 2 版使用 min，第 1 版的 s 按 `legacy_factor` 转换。采样与交付两时刻都不晚于查询时才可用，并受 `feature_ttl` 约束。在最近一次巡检的同采样分钟内用中位数降低误测影响。

### 读数采信与拒收

读数的业务身份是 `(identifier, sampled, schema, origin)`，不含投递时刻 `received`。同一业务身份出现不同 `value` 即判定 `conflicting_observation`，该身份的读数整体退役、绝不以后到值覆盖原值；`received < sampled` 为 `observation_clock_order`，未知字段为 `unknown_feature`，不兼容的 `schema/unit` 在读取时记 `incompatible_schema`。拒收行落入只追加的 `rejected_observations` 流，按签发时刻对历史查询不可见，并在回执 `details.signal_audit` 中按柜台列出 `adopted / suppressed / rejected` 及原始载荷与拒收原因。

同一采样分钟内，`trusted_origins`（默认 `registered/patrol/terminal`）的多路读数按来源各取最新后取中位数。只要存在可信票，来自 `unverified_origins`（默认 `crowdsource`）且不超过 `short_report_minutes` 的短队上报就记 `unverified_short_report_suppressed` 并不参与中位数；超过短队阈值的未核验上报仍作为普通竞争票。没有任何可信票的分钟，未核验读数是唯一可用信号，正常参与。

## 行程裁决

回执顶层 `trip_advice` 回答“这趟能不能去”，取值 `go / uncertain / no_go`，并对每个入选柜台给出独立窗口判定。预计办结时刻为 `at + round(queue_minutes*60) + service_seconds`，与目录 `closes` 按半开区间比较；再叠加 `uncertainty_buffer_seconds` 得到保守办结时刻。`basis` 逐行留存算式、关台时刻、原始余量与缓冲后余量。

- 只有新鲜实测（`source=median` 且无 `reason`）才能给出 `go`：保守办结仍不晚于关台。
- 实测能按时办结但吃掉安全余量，判 `uncertain`。
- 实测过期（`expired_observation`）、从无读数（`no_observation_as_of`）或模式不可读（`incompatible_schema`）时，排队值只采用目录 `fallback` 兜底，任何窗口都不得升级为 `go`：兜底估时仍赶不上关台判 `no_go`，否则判 `uncertain` 并在 `risks` 说明可能错过当天最后窗口。宁可提示无法确认，也不凭过期实测让人白跑。
- 任一窗口为 `go` 则整趟 `go`；否则存在 `uncertain` 即为 `uncertain`；全部 `no_go` 或无窗口为 `no_go`。


## 签发与反馈

`customs_desks` 是最终列表，`selection` 是给港区报关经办员的业务摘要。`rejected` 给出过滤原因汇总，未授权条目不参与候选统计。`binding` 记录目录、词典、限制和观测版本。上游换版后旧回执返回 `edition_changed`，客户端以新请求编号重新查询。回执内容一经签发不可变：晚到的冲突或更正只追加新观测版本与拒收记录，不会改写已存回执；回读在版本一致时原样返回，并可通过 `details.signal_audit` 复盘当时采信与拒收了哪些读数。反馈字段为 `request_id, action_id, kind, item_id, note`，同一 `action_id` 可安全重试。
