# FinScope (v1.0.0)

FinScope 是一个有完整来源审计的 **A 股多智能体研究简报系统**（FastAPI + LangGraph + React/Vite）。系统坚持「**确定性评分与硬风险熔断先行，多智能体仅在用户主动请求时解释证据**」的工程边界：缺失数据一律如实标记为「未覆盖」，绝不将缺失视为无风险，不提供自动交易，不构成投资建议。

---

## 两种使用方式

| 方式 | 适用场景 | 入口 / 启动方式 | 数据与模型 Key |
| --- | --- | --- | --- |
| **网页端（邀请制体验）** | 免部署直接体验，适合访客与内测用户 | 访问 [https://finscope.studio](https://finscope.studio)，凭管理员发放的**邀请码**注册登录 | 多租户独立隔离；支持 **BYOK**（在设置页填写个人 DeepSeek / OpenAI 兼容 Key，AES-256-GCM 独立加密存储） |
| **本地个人工作台（自部署）** | 数据完全留在本机、免登录离线/单人研究 | 见下方 [本地开发与启动](#本地开发与启动windows-powershell) 或 [单节点 Docker 部署](#1-单节点一体化部署fastapi--react--sqlite) | 本地 SQLite 缓存，默认免登录（`FINSCOPE_AUTH_REQUIRED=false`），配套 Windows 一键控制门户 |

> **如何获取线上体验邀请码**：线上站点 [https://finscope.studio](https://finscope.studio) 当前为受控内测模式（仅凭邀请码注册），如需体验请联系仓库维护者获取邀请码；或直接按本说明在本地免费部署完整工作台。

---

## 核心特性

- **全市场 A 股极速筛选与工作台**
  - 启动自动执行全市场截面预热与人气榜同步，主界面零工程按钮、毫秒级分页筛选；单股 K 线与 F10/公告/软风险按需拉取，不阻塞浏览。
  - **Obsidian Glass 专业行情终端 UI**：人气个股前十循环滚动条、Lightweight Charts v5 双窗格（K 线 / 成交量分离）与长按指标浮窗、三行六卡研究工作台与交互式 HTML 研究简报预览/导出。
- **可版本化确定性评分引擎（v3 / v4）**
  - 融合 TradingView 26 项技术指标共识、基本面财报与精确同业估值分位，内置 **v4 A 股防追高 / 价值防御策略**（含 20 日均额流动性防线、120 日位阶防追高与低波回撤因子），输出五档方向性评级：`强烈看多` / `看多` / `中立` / `看空` / `强烈看空`。
  - 支持在设置页对候选/自定义 JSON 评分策略执行全市场只读「影子对比预览」，确认无误后再升级生效；硬风险熔断与低覆盖率降档红线不可绕过。
- **多智能体对抗辩论工作流（LangGraph）**
  - 技术面、基本面、公告新闻 3 位分析师并行立论 → Bull（多头）与 Bear（空头风控）执行 1~3 轮结构化对抗质询 → Judge/Manager 逐议题裁决并强制校验 `claim_evidence` 证据引用链。
  - 支持 6-Agent 预设策略包（如机构均衡、趋势动量、严格风控等）切换、按角色微调提示词/模型、无密钥 JSON 导入导出，并按思考模式（Thinking）与辩论轮次自动匹配输出 Token 与超时预算。
- **免费数据源组合 + 可选 Tushare Pro**
  - 内置东财 F10、AKShare、Baostock、新浪与巨潮官方公告免费降级链，开箱即用；可选配置 Tushare Pro Token 提升全市场盘后同步稳定性。
- **双模运行与生产级多租户能力**
  - **本地单人模式**（默认）：零配置运行本地 SQLite + 内存线程，免登录即开即用，配套 Windows 一键 [FinScope控制门户.bat](FinScope控制门户.bat)。
  - **线上多租户模式**：Caddy 2 自动 HTTPS + Nginx 1.27 反向代理 + PostgreSQL 16（Alembic 迁移）+ Redis 7（分布式锁 / 限流 / 缓存 / PubSub）+ Celery 多队列 Worker/Beat + SSE 实时进度推送；采用**邮箱 + 密码 + 邀请码**内测注册、Argon2id 密码哈希、内存短生命周期 JWT + 轮换 `HttpOnly` Refresh Cookie、管理员 RBAC 权限分级与 **每用户独立 AES-256-GCM 加密的 BYOK（自带 API Key）存储**。

---

## 技术栈

| 层级 | 技术选型 |
| --- | --- |
| 后端框架与多智能体 | Python >= 3.11、FastAPI、Uvicorn、Pydantic v2、LangGraph、OpenAI 兼容 SDK |
| 前端工作台 | React 18、TypeScript、Vite 6、Ant Design 6、TanStack Query、Zustand、Lightweight Charts v5 |
| 存储与迁移 | 本地单人 SQLite（WAL）；线上生产 PostgreSQL 16 (`psycopg[binary,pool]`) + Alembic |
| 缓存与异步队列 | Redis 7 (AOF)、Celery（`llm.research` / `market.enrich` / `market.scheduled`）+ Beat 定时任务 |
| 认证与安全 | Argon2id、HS256 JWT + `HttpOnly` Refresh Cookie 轮换、AES-256-GCM + AAD 信封加密 |
| 反向代理与容器 | Caddy 2（自动 HTTPS / Let's Encrypt）、Nginx 1.27（SPA 托管、限流、SSE 无缓冲）、Docker 多阶段构建与 Docker Compose |

---

## 本地开发与启动（Windows PowerShell）

### 1. 安装依赖（统一使用 `.venv`）

```powershell
# Python 虚拟环境与依赖
python -m venv .venv
.venv\Scripts\python -m pip install -U pip
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\pip install -e .
Copy-Item .env.example .env

# 前端依赖
Set-Location web
npm ci
Set-Location ..
```

### 2. 启动系统

- **方式 A（推荐，Windows 一键门户）**：直接双击仓库根目录的 `FinScope控制门户.bat`，可视化一键启动 / 停止前后端服务。
- **方式 B（手动分终端启动）**：

```powershell
# 终端 1：FastAPI 后端（http://127.0.0.1:8000，健康检查 /api/v1/operations/health）
.venv\Scripts\python -m uvicorn finscope.api.main:create_app --factory --host 127.0.0.1 --port 8000

# 终端 2：React 前端（http://127.0.0.1:5173，同源代理 /api -> 127.0.0.1:8000）
Set-Location web
npm run dev -- --host 127.0.0.1 --port 5173
```

完整安装、同源代理与前端 E2E 验收命令见 [React + FastAPI 本地运行手册](docs/react_fastapi_runbook.md)。

### 3. 本地启用多租户登录（可选）

本地默认 `FINSCOPE_AUTH_REQUIRED=false`（免登录）。如需在本机开启账号体系，在 `.env` 中配置 `FINSCOPE_AUTH_REQUIRED=true`、`FINSCOPE_COOKIE_SECURE=false`、`FINSCOPE_JWT_SECRET` 与 `FINSCOPE_MASTER_ENCRYPTION_KEY`，然后运行 CLI 创建首个管理员与邀请码：

```powershell
.venv\Scripts\python -m finscope.cli create-admin --email admin@finscope.local --name 管理员
.venv\Scripts\python -m finscope.cli create-invite --created-by admin@finscope.local --max-uses 10 --note 内测
```

---

## Docker 部署

### 1. 单节点一体化部署（FastAPI + React + SQLite）

```powershell
Copy-Item .env.example .env
docker compose config --no-interpolate --quiet
docker compose up -d --build
docker compose ps
```

安全校验必须保留 `--no-interpolate --quiet`，避免环境变量展开后泄露密钥。启动后直接访问 `http://localhost:8000`（FastAPI 托管前端静态产物与 `/api/v1` 接口，健康检查为 `http://localhost:8000/api/v1/operations/health`）。本地 SQLite 运维状态可通过 `.venv\Scripts\python -m finscope.cli health` 查看；完整运维与备份恢复说明见 [部署与运维](docs/deployment_operations.md)。

### 2. 生产多租户部署（Caddy + Nginx + FastAPI + PostgreSQL 16 + Redis 7 + Celery）

```bash
# 1. 复制生产环境模板并填入域名与强随机密钥（切勿提交 .env.prod）
cp .env.prod.example .env.prod
chmod 600 .env.prod

# 2. 校验编排配置（禁止省略 --no-interpolate）
docker compose -f docker-compose.prod.yml --env-file .env.prod config --no-interpolate --quiet

# 3. 启动 8 容器生产拓扑（Caddy 自动签发 HTTPS；api 启动时自动执行 alembic upgrade head）
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build

# 4. 创建平台管理员与内测邀请码
docker compose -f docker-compose.prod.yml --env-file .env.prod exec -it api \
  python -m finscope.cli create-admin --email admin@yourdomain.com --name 管理员
docker compose -f docker-compose.prod.yml --env-file .env.prod exec api \
  python -m finscope.cli create-invite --created-by admin@yourdomain.com --max-uses 20 --note 首批内测

# 5. 可选：将本地 SQLite 历史缓存幂等迁移至 PostgreSQL
python scripts/migrate_sqlite_to_pg.py --sqlite data/finscope.db --postgres-url "$FINSCOPE_DATABASE_URL" --owner-user-id <admin_user_id>
```

完整上线流程（服务器初始化、DNS 配置、全市场首次预热、端到端验收与每日备份）见 [生产部署与上线手册](docs/specs/2026-12-21-production-deployment-finscope-studio.md)。

---

## 自动化测试与构建验收

```powershell
# 后端全量测试（必须指定 --basetemp 指向系统临时目录）
.venv\Scripts\python -m pytest --basetemp="$env:TEMP\finscope-pytest" -q

# 前端类型检查、Lint、单测与生产构建
Set-Location web
npm run typecheck
npm run lint
npm test -- --run
npm run build
Set-Location ..
```

---

## 项目结构

```text
src/finscope/
  agents/           多智能体节点、策略模型与内置 6-Agent 预设策略包
  api/              FastAPI 应用工厂、鉴权/RBAC 依赖、路由与 DTO Schema
  data/             A 股数据源适配器（Tushare/AKShare/Baostock/新浪/东财）
  graph/            LangGraph 并行分析 + 多轮多空对抗辩论 + 裁判工作流
  infra/            Redis 分布式锁、限流、缓存与 Pub/Sub 封装（支持本地降级）
  research/         确定性评分引擎、TradingView 技术共识、硬风险核查与策略注册表
  services/         认证、全市场极速预热、单股富化、影子对比、运行时加密配置与读模型
  storage/          双引擎 DB 适配器（SQLite/PostgreSQL）、AES-256-GCM 加密与多租户仓储
  workers/          Celery 多队列 Worker 与 Beat 盘后预热/僵死任务自愈任务
web/                React + Vite + Ant Design 6 前端工作台
alembic/            PostgreSQL 16 数据库结构迁移脚本
deploy/             生产级 Caddyfile（自动 HTTPS）与 Nginx 反向代理、限流、SSE 配置
scripts/            控制门户与 SQLite -> PostgreSQL 数据迁移脚本
tests/              Python 自动化验收测试（含多租户隔离、加密认证、API 边界与部署契约）
docs/               架构说明、本地运行手册与部署运维文档
```

---

## 安全与合规边界

- **研究辅助声明**：系统仅作研究辅助，不构成任何投资建议，不提供自动交易或下单功能。
- **诚实覆盖原则**：缺失或过期的数据源一律如实展示为「未覆盖 / 数据缺失」，「未发现已验证硬风险」不等于「无风险」。
- **读写分离原则**：`GET` 请求仅读取数据库/缓存，不触发外部数据源抓取或大模型调用；刷新、扫描与简报生成均由显式 `POST` 触发。
- **凭证与密钥保护**：`.env` / `.env.prod` 严禁提交或打印；前端 `VITE_*` 环境变量绝不存放任何密钥；多租户模式下每位用户的 BYOK API Key 均按账号 AAD 绑定加密落库，且接口仅返回脱敏掩码。
