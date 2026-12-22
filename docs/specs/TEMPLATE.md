# Spec: <任务名称>

## 1. 目标与非目标
- 目标：...
- 不做（明确边界）：...

## 2. 涉及目录与文件边界
- 允许修改：`src/finscope/...`、`tests/...`（按任务实际情况填写）
- 禁止修改：`web/...`、`requirements.txt`、`pyproject.toml`、`web/package.json` 及锁文件（除非本任务单明确授权）

## 3. 接口 / 数据契约（写死细节，不留模糊项）
- 路由 / 函数签名（含 HTTP 方法，明确 GET 只读 / POST 写操作边界）：
- 领域模型与字段变更（`src/finscope/models.py` / Pydantic Schema）：
- 输入校验与错误码：
- SQLite / Alembic 存储结构变化：

## 4. FinScope 硬性红线核对
- [ ] **数据源可溯源**：新增或调整的事实字段保留来源标识与时间边界
- [ ] **缺失即“未覆盖”**：无数据时显式标记“未覆盖”，不当作无风险或低风险
- [ ] **读写边界**：GET 不触发外部 Provider、LLM 或扫描；写/刷新/扫描仅由 POST 触发
- [ ] **计算与安全**：确定性评分不依赖 LLM；不泄露 `.env`、不向 `VITE_*` 写入密钥

## 5. 验收标准（Windows PowerShell 5.1，禁止 `&&`）
- [ ] 后端定向测试通过（含正常离线 fixture 与至少一条失败/边界路径）：
  `.venv\Scripts\python -m pytest <tests/path> --basetemp="$env:TEMP\finscope-pytest" -q`
- [ ] 如涉及前端，静态检查与单测通过：
  `Set-Location web; npm run typecheck; npm test -- --run; npm run lint`
- [ ] <具体业务行为验收点>

## 6. 实施与交接记录（完成后由执行方填写）
- 修改文件：
- 执行命令与真实结果：
- 对外接口 / 数据结构 / 配置变更（供另一 Agent 对接）：
- 遗留风险 / 待确认项：
