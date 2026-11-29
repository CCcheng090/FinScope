# FinScope

FinScope 是一个有来源审计的 A 股多智能体研究简报系统（FastAPI + React/Vite）：确定性评分和硬风险先给出可复核边界，技术、基本面、事件、Bull/Bear/Judge Agent 仅在用户主动请求时解释证据，不会自动下单。

## 本地开发

```powershell
# Python 虚拟环境与依赖（仅使用 .venv）
python -m venv .venv
.venv\Scripts\python -m pip install -U pip
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\pip install -e .
Copy-Item .env.example .env

# 后端验收（--basetemp 指向系统临时目录）
.venv\Scripts\python -m pytest --basetemp="$env:TEMP\finscope-pytest" -q

# 前端依赖
Set-Location web
npm ci
Set-Location ..
```

本地开发分别启动 FastAPI（`127.0.0.1:8000`）和 Vite（`127.0.0.1:5173`）：

```powershell
# 终端 1：FastAPI 后端
.venv\Scripts\python -m uvicorn finscope.api.main:create_app --factory --host 127.0.0.1 --port 8000

# 终端 2：React 前端（代理 /api -> 127.0.0.1:8000）
Set-Location web
npm run dev -- --host 127.0.0.1 --port 5173
```

完整安装、同源代理与前端 E2E 验收命令见 [React + FastAPI 本地运行手册](docs/react_fastapi_runbook.md)。

`.env` 是本机私密配置，不要提交或分享。未配置 Tushare/LLM 密钥时，系统仍可查看已缓存数据；数据未覆盖会如实显示，不能被当作无风险。

## Docker 快速启动（FastAPI + React 一体化构建）

```powershell
Copy-Item .env.example .env
docker compose config --no-interpolate --quiet
docker compose up -d --build
docker compose ps
```

安全校验必须保留 `--no-interpolate --quiet`，避免环境变量展开后显示密钥。构建完成后直接访问 `http://localhost:8000`（FastAPI 托管前端静态产物与 `/api/v1` 接口，健康检查为 `http://localhost:8000/api/v1/operations/health`）。本地 SQLite 运维状态可通过 `.venv\Scripts\python -m finscope.cli health` 查看。完整运维与备份恢复说明见 [部署与运维](docs/deployment_operations.md)。

## 项目结构

```text
src/finscope/       领域模型、数据、评分、调度、FastAPI 接口和多智能体工作流
web/                React + Vite 工作台
data/               本地 SQLite 缓存
tests/              自动化验收（含 tests/api 接口边界测试）
docs/               架构、开发与运维说明
```

系统仅作研究辅助，不构成投资建议。当前为单节点 SQLite 部署；HS300 已支持用户显式同步成分目录并扫描已有 SQLite 缓存，后台全量数据刷新与定时自动扫描尚未接通，也不提供自动交易。
