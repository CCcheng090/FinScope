# FinScope 答辩材料索引

## 主展示（Day 9）

| 材料 | 用途 | 使用时机 |
| --- | --- | --- |
| `output/finscope_day9_defense.html` | 10 页主答辩网页 | 全程投屏 |
| `docs/defense_10min_script.md` | 主讲人口播稿 | 排练与现场提示 |
| `docs/defense_demo_runbook.md` | Demo 路线与故障备用话术 | 第 3–6 分钟 |
| `docs/defense_qa.md` | 高频问答 | Q&A |

## 测试与评估（Day 8）

| 材料 | 用途 | 使用时机 |
| --- | --- | --- |
| `docs/day8_evaluation_talking_points.md` | 2 分钟评估讲稿 | 答辩第 6–8 分钟 |
| `docs/day8_test_evaluation_report.md` | 正式评估报告 | 评委追问时打开 |
| `evaluation/reports/release-a/final_v2.json` | 自动评估原始结果 | 指标溯源 |
| `evaluation/real_llm_check_20260728.md` | 真实 LLM 抽检记录 | 真实调用追问 |
| `evaluation/manual_scorecard.csv` | 人工评分表 | 后续补充，不提前宣称完成 |
| `docs/day8_failure_analysis_and_optimization.md` | 失败分类与三项优化 | 评委追问失败案例时 |

## 答辩前 30 分钟

1. 双击打开答辩网页，确认首页和第 7 页测试指标正常显示。
2. 启动 React 前端与 FastAPI 后端；若现场只展示归档，确保 SQLite 已有本地缓存。
3. 打开一份已归档研究简报；不要现场依赖新的 LLM 生成结果。
4. 将报告、Demo 录屏/截图和本文件放入同一文件夹或浏览器标签页。
5. 不展示 `.env`、Token、内部 Prompt 或 Agent 思维链。
