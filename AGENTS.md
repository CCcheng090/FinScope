# AGENTS.md — FinScope (v0.4.0)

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
