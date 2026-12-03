# 港区报关窗口告示索引的数据处理

- 领域 AI/ML / 搜索与推荐

## 功能模块

| 模块 | 操作 | 对外入口 | 核心文件 | 测试 |
|---|---|---|---|---|
| M1 词典与上下文 | 输入“夜班报关”，查找当前有效叫法“夜间窗口”并保留位置。 | lexicon | `src/quaybulletin/declaration_intent/contracts.py` `src/quaybulletin/declaration_intent/phrases.py` `src/quaybulletin/declaration_intent/service.py` | `tests/test_declaration_intent.py` |
| M2 目录增量与签发 | 值台排班员隔离坏行，签发或恢复报关窗口值台变更告示相关名册。 | stage、publish、restore | `src/quaybulletin/bulletin_editions/contracts.py` `src/quaybulletin/bulletin_editions/changes.py` `src/quaybulletin/bulletin_editions/service.py` | `tests/test_bulletin_editions.py` |
| M3 准入和限制 | 符合申报级别，且窗口已经完成开台登记。窗口与限制版本按请求时刻读取。 | restrictions | `src/quaybulletin/terminal_opening/contracts.py` `src/quaybulletin/terminal_opening/eligibility.py` `src/quaybulletin/terminal_opening/service.py` | `tests/test_terminal_opening.py` |
| M4 候选发现 | 在可见条目上构建倒排表，结合当前业务的第二个候选来源。 | notice | `src/quaybulletin/desk_postings/contracts.py` `src/quaybulletin/desk_postings/matching.py` `src/quaybulletin/desk_postings/service.py` | `tests/test_desk_postings.py` |
| M5 特征兼容 | 按采样和到达双时点读取等候分钟，并提供明确的目录兜底。 | observations | `src/quaybulletin/queue_estimates/contracts.py` `src/quaybulletin/queue_estimates/history.py` `src/quaybulletin/queue_estimates/service.py` | `tests/test_queue_estimates.py` |
| M6 业务裁决 | 按照目录、匹配证据和实测信号编排按签发生效时点检索的报关柜台。 | notice | `src/quaybulletin/counter_selection/contracts.py` `src/quaybulletin/counter_selection/selection.py` `src/quaybulletin/counter_selection/service.py` | `tests/test_counter_selection.py` |
| M7 签发和回读 | 生成按签发生效时点检索的报关柜台的可追溯摘要，根据实时生效版本校验反馈与回读。 | receipt、feedback | `src/quaybulletin/counter_advice/contracts.py` `src/quaybulletin/counter_advice/audit.py` `src/quaybulletin/counter_advice/service.py` | `tests/test_counter_advice.py` |
| M8 信号完整性 | 同采样分钟可信多路实测优先，未核验短队上报抑制；冲突、坏行与过期读数全程留痕。 | observations、receipt | `src/quaybulletin/queue_estimates/history.py` `src/quaybulletin/queue_estimates/contracts.py` | `tests/test_signal_integrity.py` |
| M9 行程裁决 | 基于关台时刻、排队实测与办理时长判定这趟能不能去，并把算式依据写入回执。 | notice、receipt | `src/quaybulletin/trip_advice/contracts.py` `src/quaybulletin/trip_advice/verdict.py` | `tests/test_trip_advice.py` `tests/test_receipt_evidence.py` |

## 边界与回归验证

| 编号 | 场景 | 常见错误 | 处理方式 | 实现 | 用例 |
|---|---|---|---|---|---|
| TRAP-19 | 同一短语有多个词条 | 解析顺序左右最终词 | 显式优先级和稳定平局规则 | `src/quaybulletin/declaration_intent/service.py` | `tests/test_declaration_intent.py::TestGlossary::test_competing_rules_have_deterministic_priority` |
| TRAP-23 | 相邻窗口共用边界 | 边界时刻重复放行 | 按半开区间读取有效窗口 | `src/quaybulletin/terminal_opening/eligibility.py` | `tests/test_terminal_opening.py::TestEligibility::test_adjacent_windows_are_half_open` |
| TRAP-26 | 两位审核员准备同一版增量 | 迟到签发覆盖新目录 | 发布时比较目录世代 | `src/quaybulletin/bulletin_editions/service.py` | `tests/test_bulletin_editions.py::TestEdition::test_concurrent_review_cannot_overwrite_newer_generation` |
| TRAP-35 | 准入条件过滤全部候选 | 空候选仍计算相关性或回退旧结果 | 掩码后无结果直接返回原因 | `src/quaybulletin/desk_postings/service.py` | `tests/test_service_entry.py::TestBusinessEntry::test_rollback_must_not_resurrect_suspended_result` |
| TRAP-42 | 特征已采集但请求时尚未交付 | 事后看到的读数改变历史顺序 | 同时检查采样与接收时刻 | `src/quaybulletin/queue_estimates/history.py` | `tests/test_queue_estimates.py::TestSignal::test_future_and_late_arrival_never_enter_early_decision` |
| TRAP-43 | 可见目录为空或没有相关条目 | 空集上错误打分 | 为全过滤与无召回分别编码 | `src/quaybulletin/desk_postings/service.py` | `tests/test_desk_postings.py::TestRecall::test_empty_corpus_and_zero_relevant_terms_are_distinct` |
| TRAP-45 | 混用全角标识、组合重音与符号 | 替换时偏移落在相邻词 | 每个词保留原文位置范围 | `src/quaybulletin/declaration_intent/phrases.py` | `tests/test_declaration_intent.py::TestGlossary::test_original_offsets_with_fullwidth_and_combining_mark` |
| TRAP-50 | 两个通道原始分数尺度不同 | 原始分值较大的路线盖过其他候选 | 按名次融合并用固定输入对账 | `src/quaybulletin/desk_postings/matching.py` | `tests/test_desk_postings.py::TestRecall::test_reciprocal_rank_resists_raw_score_scale` |
| TRAP-53 | 无关的长查询和当前请求混跑 | 跨请求状态影响当前分数 | 每个查询用自己的词集合与上下文 | `src/quaybulletin/desk_postings/service.py` | `tests/test_desk_postings.py::TestRecall::test_prior_query_does_not_change_scores_for_current_request` |
| TRAP-54 | 更新词典、目录或权限后继续使用旧回执 | 新版本仍返回旧候选或旧证据 | 为索引键和回执绑定上游版本 | `src/quaybulletin/counter_advice/audit.py` | `tests/test_counter_advice.py::TestReceipt::test_stale_receipt_rejected_even_on_repeat` |
| TRAP-61 | 整分钟刚过的单笔未核验短队上报 | 短队值挤掉前一秒多路登记实测 | 同分钟可信来源多路投票优先，未核验短队记 `unverified_short_report_suppressed` | `src/quaybulletin/queue_estimates/history.py` | `tests/test_signal_integrity.py::TestSameMinuteSuppression::test_unverified_short_report_cannot_displace_prior_second_multi_origin_measurement` |
| TRAP-62 | 晚到的更正记录重发同一采样读数 | 新值静默覆盖原值，历史无法复盘 | 按 `(柜台,采样,模式,来源)` 业务身份判冲突，冲突身份整体退役并写入只追加拒收流 | `src/quaybulletin/queue_estimates/history.py` `src/quaybulletin/storage.py` | `tests/test_signal_integrity.py::TestPersistedRejections::test_late_correction_is_rejected_on_conflict_and_bad_value_never_takes_effect` |
| TRAP-63 | 实测过期后仍给出确定的可办推荐 | 凭登记兜底估时让人白跑或错过末窗 | 过期/无实测不升级 `go`，保守判 `uncertain` 并在 `risks` 说明 | `src/quaybulletin/trip_advice/verdict.py` | `tests/test_receipt_evidence.py::TestReceiptEvidenceLifecycle::test_expired_measurement_forces_uncertain_even_when_fallback_looks_safe` |
| TRAP-64 | 临近关台窗口能否办完 | 只给候选不给办结把握，或用点估计硬下结论 | 预计办结叠加安全缓冲与半开关台区间比较，逐窗口 `go/uncertain/no_go` 并留存 `basis` | `src/quaybulletin/trip_advice/verdict.py` | `tests/test_trip_advice.py::TestTripVerdict::test_measured_window_fitting_only_without_buffer_is_uncertain` |
| TRAP-65 | 别区补报或换版混入本区回执 | 跨区读数改变本地采信结果 | 读数按柜台分区、回执按 `(principal,request_id)` 隔离，跨区条目不进本地 `signal_audit` | `src/quaybulletin/queue_estimates/service.py` `src/quaybulletin/storage.py` | `tests/test_receipt_evidence.py::TestReceiptEvidenceLifecycle::test_other_district_supplement_never_enters_local_receipt` |

版本、金额和数量均以响应中的来源数据复核。单候选倒排分数与解析式对账，放大一路分数后名次融合结果须保持稳定。
