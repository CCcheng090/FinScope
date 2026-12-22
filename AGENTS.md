# AGENTS.md — FinScope (v1.0.0)

## 项目定位

A 股多智能体研究简报系统（Python >= 3.11 + FastAPI + React/Vite）。确定性评分和硬风险先给出可复核边界，Agent 仅在用户主动请求时解释证据，不自动下单，不构成投资建议。

## 目录职责

| 路径 | 职责 |
| --- | --- |
| `src/finscope/` | 领域模型、数据源与缓存、确定性评分、风险边界、离线调度、FastAPI（含生产静态托管）与多智能体工作流 |
| `web/` | React + Vite 前端工作台（对接 FastAPI `/api/v1`） |
| `data/` | 本地 SQLite 缓存库（`finscope.db` 等运行时数据） |
| `tests/` | Python 自动化验收测试（含 `tests/api/` 接口边界测试与部署契约测试） |
| `docs/` | 架构、运行手册（`react_fastapi_runbook.md`）与运维文档（`deployment_operations.md`） |

## 常用命令（Windows PowerShell，项目根目录执行）

### 1. 安装依赖（仅使用 `.venv`，禁止装到全局 Python）

```powershell
# Python 虚拟环境与依赖
python -m venv .venv
.venv\Scripts\python -m pip install -U pip
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\pip install -e .

# 前端依赖
Set-Location web
npm install
Set-Location ..
```

### 2. 测试与构建（`pytest` 必须指定 `--basetemp` 指向系统临时目录）

```powershell
# 完整 Python 测试（禁止省略 --basetemp，避免在项目根生成 .pytest-tmp-* 垃圾目录）
.venv\Scripts\python -m pytest --basetemp="$env:TEMP\finscope-pytest" -q

# 仅跑 FastAPI 接口边界测试
.venv\Scripts\python -m pytest tests/api --basetemp="$env:TEMP\finscope-pytest-api" -q

# 前端类型检查、单测、lint、构建
Set-Location web
npm run typecheck
npm test -- --run
npm run lint
npm run build
Set-Location ..
```

### 3. 本地前后端分别启动

```powershell
# 终端 1：FastAPI 后端（http://127.0.0.1:8000，健康检查 /api/v1/operations/health）
.venv\Scripts\python -m uvicorn finscope.api.main:create_app --factory --host 127.0.0.1 --port 8000

# 终端 2：React/Vite 前端（http://127.0.0.1:5173，代理 /api -> 127.0.0.1:8000）
Set-Location web
npm run dev -- --host 127.0.0.1 --port 5173
```

### 4. Docker 一体化部署（FastAPI + React，8000 端口）

```powershell
docker compose config --no-interpolate --quiet
docker compose up -d --build
docker compose ps
```

## 硬性约束

- **密钥与环境**：`.env` 严禁提交、打印或截图；严禁把任何 API/Provider 密钥写入 `VITE_*` 前端环境变量；校验 compose 配置须带 `docker compose config --no-interpolate --quiet`。
- **禁止入库目录**：`data/`（SQLite 与缓存，不含 `data/demo/`）、`web/node_modules/`、`web/dist/`、`.venv/`、`*.egg-info/`、测试临时目录与运行日志均不得入库。
- **测试临时目录**：运行 `pytest` 必须带 `--basetemp="$env:TEMP\finscope-pytest"`，禁止在仓库根目录遗留 `.pytest-tmp-*`。
- **数据源可溯源**：新增数据源必须保留完整来源审计信息与时间边界，不得引入不可复核数据。
- **缺失即"未覆盖"**：没有数据必须如实显示"未覆盖"，严禁当作无风险或低风险；"未发现已验证硬风险"不等于"无风险"。
- **读写边界**：GET 请求只读 SQLite 或冻结归档，不触发外部 Provider、LLM 或扫描；强制刷新、生成简报、缓存扫描只允许由显式 POST 触发。
- **解释器隔离**：所有 Python/pip/pytest/uvicorn 命令统一走 `.venv\Scripts\`。

## 多 Agent 协作规范（Orca + Antigravity + Codex）

### 角色与目录归属

| 角色 | 默认负责范围 | 典型产出 |
| --- | --- | --- |
| Antigravity (`agy`) | 需求澄清、架构与 Spec、`web/` 前端与交互、`docs/` 文档、浏览器联调验收 | `docs/specs/*.md`、前端实现、联调验收结论 |
| Codex (`codex`) | `src/finscope/` 后端核心逻辑、`alembic/` 迁移、`tests/`、`scripts/`、合并前独立 Code Review | 后端与测试实现、二级审查清单 |
| 人工（负责人） | 需求拍板、凭据与 `.env`、分歧裁决、最终提交与合并放行 | 合并与发布决策 |

- **跨端共享边界**：修改 `src/finscope/models.py`、`/api/v1` 接口契约、`pyproject.toml`、`requirements.txt`、`web/package.json`、锁文件或 Docker 配置前，必须先在 `docs/specs/*.md` 明确契约并确认。
- **依赖变更限制**：未经用户确认，禁止新增外部依赖、修改锁文件或删除已有功能。

### 多 Agent Git 安全红线

- 默认假设仓库存在多个 Agent 并行工作，只显式操作自己修改的文件，禁止覆盖无关未暂存改动。
- 严禁执行：`git add -A`、`git add .`、`git checkout .`、`git reset --hard`、`git clean -fd`、`git stash`、`git push --force`。
- 除非用户明确要求，否则不要执行 `git commit` 或 `git push`。
- 同一 Worktree 内同一时刻只允许一个 Agent 写代码；并行改动必须拆分到独立 Worktree，开新 Worktree 前先确保当前分支具备干净的提交点（`HEAD`）。

### 并行 Worktree 环境隔离（Windows）

- **禁止跨 Worktree 共享 `.venv`**：本项目使用 `pip install -e .`，共享 `.venv` 会把导入路径绑定到主仓 `src`，导致新 Worktree 跑测命中旧代码。新 Worktree 应独立建 `.venv`（或在运行前确认实际导入的是当前 Worktree 的 `src`）。
- **端口与 SQLite 隔离**：并行 Worktree 启动服务须使用独立端口（如后端 `8001`、前端 `5174`），并通过环境变量 `FINSCOPE_DATABASE_PATH` 指向独立 SQLite 文件；严禁多个 Worktree 并发写入主仓 `data/finscope.db`。
- **交接与审查**：两个 Agent 通过 `docs/specs/*.md` 和 `git diff` 对齐上下文；合并前由 Codex 执行二级 Code Review（Blocker / Suggestion），仅 Blocker 阻断合并，同一 Diff 返工上限 2 轮，超过 2 轮交由用户裁决。
