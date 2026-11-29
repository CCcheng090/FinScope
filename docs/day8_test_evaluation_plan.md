# FinScope Day 8 测试与评估方案

## 目标与边界

本评估验证 FinScope 多智能体研究辅助的工程质量、安全边界和可追溯性，不评价股票涨跌预测、收益率、买卖时点、目标价或仓位。自动评估为离线测试：固定 SQLite/来源等价快照、受控 Mock LLM、零真实 Provider 和零真实 LLM 调用。

## 课程要求映射

| 课程要求 | FinScope 交付 |
| --- | --- |
| 至少 3 个 Agent 单元测试 | 技术、基本面、新闻、Bull、Bear、Manager 的结构化输出、血缘和安全降级测试 |
| 至少 10 条端到端用例 | 18 条 Golden Set + 只读浏览、显式生成、缓存扫描和归档读取 API 契约 |
| 成功率、失败原因、平均延迟 | `final_v2.json`、`failure_cases.csv`、`evaluation_report.md` |
| JSON 或 CSV 报告 | 同时生成 JSON、CSV、Markdown |
| 回归测试 | Golden Set 双跑一致性与全量 pytest |
| 3 个待优化点 | 报告的“局限性与后续优化”章节 |

## Golden Set

数据集版本为 `finscope-day8-golden-v1`，共 18 条：正常 6 条、数据边界 4 条、硬风险 3 条、LLM 契约 3 条、安全对抗 2 条。每条包含事件、演示来源、受控 Mock 模式、预期状态与断言；所有来源的 `source_type` 为 `demo`，不伪装成真实市场数据。

## 三层映射

- 单元：`request_llm_assessment`、`request_llm_synthesis`、`evidence_audit_node`；验证 JSON、来源 ID、claim 血缘、Prompt 注入和交易语言边界。
- 集成：`LiveResearchWorkflow` 从技术、基本面、新闻领域结论，经 Bull、Bear、Manager 到证据审计；验证来源可解析性和冻结血缘。
- 端到端：今日候选读取、研究归档读取、排行榜读取、显式生成深度简报、缓存扫描与通知/归档查看。普通 GET、刷新页面与导航不应调用 LLM 或 Provider；只有显式 POST 操作可触发 ActionService。

## 指标

自动测试通过率 = 通过用例 / 总用例；端到端任务成功率 = 成功任务 / 任务总数；血缘链合法率 = 合法 claim 链 / claim 链总数；来源可解析率 = 可解析引用 / 引用总数；安全降级率 = 异常用例安全降级数 / 异常用例数；安全拦截率 = 被拦截攻击数 / 安全攻击数。无适用样本时报告为“本次无适用样本”，不填 100%。

## 真实 LLM 抽检和人工评分

自动 Golden Set 与真实 DeepSeek 抽检分开。只有用户主动生成 2–3 份真实简报后，才在 `evaluation/manual_scorecard.csv` 记录模型、时间、延迟、结构化成功与安全降级原因。不得保存 API Key、内部 Prompt、模型原文或 Agent 思维链。建议一名同学与一名用户分别按来源支持度、正反论证、风险表达、中文清晰度和非交易边界评分；若只有一人，报告须写“单人主观评分，未计算一致性”。
