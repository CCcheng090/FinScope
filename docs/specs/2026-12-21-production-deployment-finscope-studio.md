# Spec & Runbook: FinScope 生产环境部署上线（Azure HK + finscope.studio）

> **用途**：本文件为 Antigravity (`agy`) 核实仓库源码后输出的标准化上线方案与任务交接单，可直接交给 Codex (`codex`) 执行上线前生产加固、服务器部署、初始化与端到端验收。  
> **安全红线**：本文档不含任何真实密钥、密码、私钥或服务器 IP；执行过程中严禁将 `.env.prod`、`*.pem`、数据库密码、JWT Secret、加密主密钥或 LLM/Tushare 凭据提交到 Git、打印到终端日志或截图外泄。

---

## 1. 目标、非目标与已核实基线

### 1.1 目标
1. 验证 Azure 香港主机 `finscope-hk` 的国内直连延迟及 A 股行情/财报/DeepSeek 上游连通性。
2. 补齐当前仓库 `docker-compose.prod.yml` 的 4 项生产上线缺口（HTTPS 自动 TLS、镜像内置 `curl` 降级通道、4 GiB 内存防 OOM 调优、生产契约测试）。
3. 将 `finscope.studio` 解析至 `finscope-hk`，部署完整多租户生产栈（Caddy + Nginx + FastAPI + PostgreSQL 16 + Redis 7 + Celery Workers/Beat），完成数据库迁移、管理员/邀请码初始化、首次全市场数据预热及端到端线上验收。

### 1.2 非目标（明确不做）
- 不修改确定性评分引擎、多智能体编排逻辑或前端业务功能。
- 不修改单机本地版 `docker-compose.yml` 与 `.env.example`（必须继续通过 `tests/test_p5_deployment_artifacts.py` 既有契约测试）。
- 不接入付费 CDN/商业 SSL，也不在 Phase 1 引入 RabbitMQ（继续使用 Redis 作为 Broker）。

### 1.3 已核实的资源与代码基线
- **域名**：`finscope.studio`（Name.com 注册，到期 `2027-12-21`，自动续订 `OFF`，WHOIS 隐私 `ON`）。
- **云服务器**：Microsoft Azure for Students
  - 资源组：`finscope-rg`
  - 虚拟机：`finscope-hk`（区域 `East Asia / 香港`）
  - 规格：`Standard_B2als_v2`（2 vCPU / 4 GiB RAM / x64 / 30 GiB Standard SSD）
  - 系统：`Ubuntu Server 24.04 LTS`
  - 登录方式：SSH 公钥（用户名 `azureuser`，私钥文件 `finscope-hk_key.pem`）
  - 入站安全组（NSG）：已放行 `SSH (22)`、`HTTP (80)`、`HTTPS (443)`
- **代码仓库**：`https://github.com/CCcheng090/FinScope`（`main` 分支已包含 Phase 1 多租户架构）：
  - 多阶段构建：`Dockerfile`（`frontend-builder` / `web-nginx` / `app`）
  - 生产编排：`docker-compose.prod.yml`（`nginx` / `api` / `worker-llm` / `worker-market` / `beat` / `postgres:16-alpine` / `redis:7-alpine`）
  - 反向代理：`deploy/nginx.conf`（已含 `/api/v1/auth/(login|register)` 限流与 SSE 无缓冲代理）
  - 数据库迁移：`alembic/versions/0001_initial_postgres.py`、`0002_screener_v4_factors.py`
  - 可选 SQLite 迁 PG 脚本：`scripts/migrate_sqlite_to_pg.py`
  - CLI 运维命令：`python -m finscope.cli create-admin`、`create-invite`

---

## 2. Codex 代码改动边界（Phase 1 加固阶段）

- **允许修改 / 新增**：
  - `Dockerfile`（仅在 `app` 阶段补充 `curl` 与 `ca-certificates`）
  - `docker-compose.prod.yml`（接入 Caddy HTTPS、内存/并发调优、启动依赖顺序、日志轮转）
  - `deploy/Caddyfile`（新增，自动 HTTPS + SSE 透传）
  - `deploy/nginx.conf`（新增可信代理真实 IP 还原与 `X-Forwarded-Proto` 透传）
  - `.env.prod.example`（补充 `FINSCOPE_DOMAIN` 与可选并发变量，严禁含真实密钥）
  - `tests/test_prod_deployment_artifacts.py`（新增生产部署契约测试）
- **禁止修改**：
  - `docker-compose.yml`、`.env.example`、`pyproject.toml`、`requirements.txt`、`web/package.json` 及锁文件
  - `src/finscope/` 核心业务逻辑与 `web/` 前端页面代码（若发现生产代理路径缺陷，先停下与用户确认）
- **Git 红线**：
  - 仓库当前可能存在其他未提交的前端/文档改动，Codex **只操作上述白名单文件**，严禁执行 `git add -A`、`git add .`、`git checkout .`、`git reset --hard`、`git clean -fd`、`git stash`、`git push --force`。
  - 未经用户明确指令，不执行 `git commit` / `git push`。

---

## 3. 核实出的 4 项上线前必改缺口（Phase 1）

在把代码推到服务器前，Codex 必须先在本地完成以下 4 项加固并通过契约测试：

### 3.1 补齐 HTTPS / TLS 自动终止（Caddy 前置 Nginx）
- **现状问题**：`docker-compose.prod.yml` 当前仅通过 `nginx` 暴露 `80` 端口（纯 HTTP）；但 `.env.prod.example` 默认 `FINSCOPE_COOKIE_SECURE=true`，`src/finscope/api/routers/auth.py` 会为 Refresh Token Cookie 附加 `Secure` 属性，纯 HTTP 下浏览器会直接丢弃该 Cookie，导致无法维持登录态。
- **实施方案**：
  1. 新增 `deploy/Caddyfile`：
     ```caddyfile
     {$FINSCOPE_DOMAIN:finscope.studio} {
         encode zstd gzip

         # SSE 实时任务进度流：显式禁用缓冲
         @sse path_regexp ^/api/v1/research-runs/jobs/[^/]+/stream$
         handle @sse {
             reverse_proxy nginx:80 {
                 flush_interval -1
                 header_up X-Forwarded-Proto {scheme}
             }
         }

         handle {
             reverse_proxy nginx:80 {
                 header_up X-Forwarded-Proto {scheme}
             }
         }
     }
     ```
  2. 在 `docker-compose.prod.yml` 新增 `caddy` 服务（镜像 `caddy:2-alpine`）：
     - 映射端口：`80:80`、`443:443`
     - 挂载：`./deploy/Caddyfile:/etc/caddy/Caddyfile:ro`、`caddy-data:/data`、`caddy-config:/config`
     - 环境变量：`FINSCOPE_DOMAIN: ${FINSCOPE_DOMAIN:-finscope.studio}`
     - 依赖：`depends_on: nginx: condition: service_started`
     - 新增命名卷 `caddy-data`、`caddy-config`
  3. 移除 `nginx` 服务的 `ports:` 宿主机映射（仅留在 Docker 内部网络供 Caddy 反代，避免用户绕过 HTTPS 直接访问 80 端口；若需本地无域名 HTTP 联调，可另外使用 override 文件）。
  4. 更新 `deploy/nginx.conf`：
     - 在 `server` 块中还原 Caddy 透传的真实客户端 IP，避免 `limit_req` 把所有公网用户都按 Caddy 容器 IP 合并限流：
       ```nginx
       set_real_ip_from 10.0.0.0/8;
       set_real_ip_from 172.16.0.0/12;
       set_real_ip_from 192.168.0.0/16;
       real_ip_header X-Forwarded-For;
       real_ip_recursive on;
       ```
     - 将反向代理头的 `proxy_set_header X-Forwarded-Proto $scheme;` 改为优先透传上游协议（可在 `http`/`server` 用 `map` 或直接透传 `$http_x_forwarded_proto` 兜底 `$scheme`），确保后端准确感知 HTTPS。

### 3.2 `Dockerfile` 的 `app` 阶段安装 `curl` 与 `ca-certificates`
- **现状问题**：`src/finscope/services/http_resilience.py` 在 `urllib` 遇东财/新浪 TLS 指纹拦截时会自动降级调用系统 `curl`，而 `python:3.11-slim` 默认未安装 `curl`。
- **实施方案**：在 `Dockerfile` 的 `app` 阶段（`USER finscope` 之前）加入：
  ```dockerfile
  RUN apt-get update \
      && apt-get install -y --no-install-recommends curl ca-certificates \
      && rm -rf /var/lib/apt/lists/*
  ```
- **约束**：保留 `tests/test_p5_deployment_artifacts.py` 校验的全部关键指令（`node:22-alpine`、`npm ci`、`npm run build`、`python:3.11-slim`、`pip install .`、`web/dist`、`USER finscope`、`EXPOSE 8000`、`finscope.api.main:create_app`）。

### 3.3 适配 `Standard_B2als_v2`（2 vCPU / 4 GiB RAM）的防 OOM 调优
- **现状问题**：当前 `worker-llm` 默认 prefork `--concurrency=4`（5 个 Python 进程）、`worker-market` 默认 prefork `--concurrency=2`（3 个 Python 进程），叠加 `api --workers 2`、`beat`、`postgres`、`redis`，在 4 GiB 内存下执行全市场 5,500 股预热时存在 OOM 风险；且 worker 启动未等待 `api` 执行完 `alembic upgrade head`。
- **实施方案（修改 `docker-compose.prod.yml` 与 `.env.prod.example`）**：
  1. `worker-llm`：改用线程池 `--pool=threads --concurrency=${CELERY_LLM_CONCURRENCY:-4}`（LLM 简报为网络 I/O 密集型，共享单进程内存可省约 600MB+ RAM）。
  2. `worker-market`：调整为 `--concurrency=${CELERY_MARKET_CONCURRENCY:-1}`（全市场同步本就受 `warmup:global` 分布式锁保护，单进程即可避免重复内存占用）。
  3. `worker-llm`、`worker-market`、`beat` 的 `depends_on` 补充 `api: condition: service_healthy`，确保 `alembic upgrade head` 完成后再启动 Worker。
  4. `redis` 的 `--maxmemory` 调整为 `128mb`。
  5. 为所有服务统一添加日志轮转锚点（避免写满 30 GiB 磁盘）：
     ```yaml
     x-logging: &default-logging
       driver: json-file
       options:
         max-size: "20m"
         max-file: "3"
     ```
  6. 确认 `postgres`、`redis`、`api`、`worker-*`、`beat` **全部不暴露宿主机 `ports:`**。

### 3.4 新增生产部署契约测试与本地验证
- 新增 `tests/test_prod_deployment_artifacts.py`，至少覆盖：
  1. `Dockerfile` 包含 `curl` 与 `ca-certificates` 安装。
  2. `docker-compose.prod.yml` 包含 `caddy`（映射 `80:80`、`443:443`）、`nginx` 不暴露宿主机端口、`postgres`/`redis`/`api` 不暴露宿主机端口、`worker-llm` 使用 threads 池、`worker-market` 默认并发 1、所有服务含 `logging` 限制。
  3. `deploy/Caddyfile` 显式对 `/api/v1/research-runs/jobs/[^/]+/stream` 配置 `flush_interval -1`。
  4. `deploy/nginx.conf` 配置了 `real_ip_header X-Forwarded-For`。
  5. `.env.prod.example` 包含 `FINSCOPE_DOMAIN=finscope.studio` 与 `FINSCOPE_ALLOWED_ORIGINS=https://finscope.studio`，且不含 `sk-` 或真实密钥。
- **本地验收命令（Windows PowerShell 5.1，禁止 `&&`）**：
  ```powershell
  .venv\Scripts\python -m pytest tests/test_p5_deployment_artifacts.py tests/test_prod_deployment_artifacts.py --basetemp="$env:TEMP\finscope-pytest" -q
  docker compose config --no-interpolate --quiet
  docker compose -f docker-compose.prod.yml config --no-interpolate --quiet
  ```

---

## 4. 服务器上线全流程（Phase 0 → Phase 6）

> **前置人工动作**：请先在 Azure 控制台 `finscope-hk` → 概述页复制 **公共 IP 地址**（下文记作 `<AZURE_PUBLIC_IP>`），并确认本机私钥 `finscope-hk_key.pem` 路径；同时将 Phase 1 改动经用户确认后合入并推送到 `origin/main`。

### Phase 0：网络延迟与 A 股数据源连通性验收（门禁）
1. **国内直连延迟测速**（在用户本地 Windows PowerShell，**关闭科学上网/代理**）：
   ```powershell
   ping -n 20 <AZURE_PUBLIC_IP>
   ```
   - 预期：延迟稳定在 `30~90ms` 左右，丢包率 `0%`（建议白天与晚高峰各测一次）。
2. **SSH 登录测试**（Windows PowerShell，先收紧 `.pem` 权限避免 OpenSSH 拒登）：
   ```powershell
   ssh -i "<path\to\finscope-hk_key.pem>" azureuser@<AZURE_PUBLIC_IP>
   ```
3. **香港机房上游数据源连通性测试**（在 `finscope-hk` 内执行）：
   ```bash
   # 1. 腾讯实时行情与 PE/PB 批量接口
   curl -sS -w "\nHTTP=%{http_code} TIME=%{time_total}s\n" "https://qt.gtimg.cn/q=sh600519,sz000001" | head -n 5

   # 2. 东财全市场财报数据中心接口
   curl -sS -w "\nHTTP=%{http_code} TIME=%{time_total}s\n" \
     -H "Referer: https://data.eastmoney.com/" \
     "https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_LICO_FN_CPD&columns=SECURITY_CODE,REPORTDATE,BASIC_EPS&pageNumber=1&pageSize=2" | head -c 300; echo

   # 3. 新浪资金流接口
   curl -sS -w "\nHTTP=%{http_code} TIME=%{time_total}s\n" \
     -H "Referer: https://finance.sina.com.cn/" \
     "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/MoneyFlow.ssl_qsfx_zjlrqs?page=1&num=2&sort=opendate&asc=0&daima=sh600519" | head -c 300; echo

   # 4. DeepSeek API 连通性（不传 Key，返回 401/200 均说明网络畅通）
   curl -sS -o /dev/null -w "HTTP=%{http_code} TIME=%{time_total}s\n" "https://api.deepseek.com/v1/models"
   ```
   - **门禁判定**：前 3 个国内数据源返回 `HTTP=200` 且含有效行情/JSON 数据，第 4 个 DeepSeek 返回 `HTTP=401` 或 `200`（非超时/403 地区封锁），方可进入下一步；若任一上游被阻断，立即停止并汇报。

### Phase 2：域名 DNS 解析配置（Name.com）
1. 登录 Name.com → `我的域` → `finscope.studio` → **管理 DNS 记录**。
2. 添加 DNS 记录（**不要**套海外代理 CDN，直接 A 记录指向香港机以保持国内低延迟）：
   | 类型 | 主机（Host） | 目标值（Answer） | TTL |
   | --- | --- | --- | --- |
   | `A` | `@`（留空表示根域名） | `<AZURE_PUBLIC_IP>` | `300` |
   | `A`（可选） | `www` | `<AZURE_PUBLIC_IP>` | `300` |
3. 验证生效（约 1~5 分钟）：
   ```powershell
   nslookup finscope.studio 223.5.5.5
   ```
   - 确认返回地址为 `<AZURE_PUBLIC_IP>` 后再启动 Caddy，确保 Let's Encrypt HTTP-01 证书签发一次通过。
4. 留意 Gmail，及时点击 Name.com 发来的 **ICANN 邮箱确认邮件**（否则 15 天后域名会被暂停解析）。

### Phase 3：`finscope-hk` 服务器环境初始化（Ubuntu 24.04 LTS）
在 `finscope-hk` 上以 `azureuser` 执行：

```bash
# 1. 系统更新与时区（中国标准时间，便于日志与 15:40 收盘预热对齐）
sudo apt-get update && sudo apt-get upgrade -y
sudo timedatectl set-timezone Asia/Shanghai

# 2. 开启 4 GiB Swap（防止 npm build / 全市场同步触发 OOM）
sudo fallocate -l 4G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-finscope-swap.conf
sudo sysctl --system
free -h

# 3. 安装 Docker Engine + Docker Compose v2 插件（官方源）
sudo apt-get install -y ca-certificates curl gnupg git ufw
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg
echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
  $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker "$USER"

# 4. 配置 UFW 防火墙（仅开放 22/80/443）
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw --force enable
sudo ufw status

# 5. 准备应用目录并拉取代码（如为私有仓请配置 GitHub Deploy Key）
sudo mkdir -p /opt/finscope /opt/finscope-backups
sudo chown -R "$USER:$USER" /opt/finscope /opt/finscope-backups
git clone https://github.com/CCcheng090/FinScope.git /opt/finscope
```
> 执行 `usermod -aG docker` 后**重新 SSH 登录一次**使 docker 组权限生效。

### Phase 4：生成 `.env.prod` 并启动生产栈
在 `/opt/finscope` 目录执行：

```bash
cd /opt/finscope
cp .env.prod.example .env.prod
chmod 600 .env.prod
```

按以下规则安全生成密钥并写入 `/opt/finscope/.env.prod`（**注意**：`POSTGRES_PASSWORD` 必须使用纯字母数字/hex，严禁包含 `@ : / ? # %` 等 URL 保留字符，否则 `postgresql://finscope:${POSTGRES_PASSWORD}@postgres:5432/finscope` 会解析失败）：

```bash
# 使用纯 hex/urlsafe 安全生成，直接写入或手动填入 .env.prod（不要把输出贴进任何文档或聊天记录）
python3 - <<'EOF'
import base64, os, secrets
print("POSTGRES_PASSWORD=" + secrets.token_hex(24))
print("FINSCOPE_JWT_SECRET=" + secrets.token_hex(32))
print("FINSCOPE_MASTER_ENCRYPTION_KEY=" + base64.urlsafe_b64encode(os.urandom(32)).decode("ascii"))
EOF
```

确认 `.env.prod` 核心字段：
- `FINSCOPE_ENV=production`
- `FINSCOPE_DOMAIN=finscope.studio`
- `FINSCOPE_ALLOWED_ORIGINS=https://finscope.studio`
- `FINSCOPE_COOKIE_SECURE=true`
- `POSTGRES_PASSWORD=<上面生成的 48 位 hex>`
- `FINSCOPE_JWT_SECRET=<上面生成的 64 位 hex>`
- `FINSCOPE_MASTER_ENCRYPTION_KEY=<上面生成的 32 字节 urlsafe base64>`
- `TUSHARE_TOKEN=`（留空或填入管理员自己的 Tushare Token；用户自己的 DeepSeek Key 走前端设置页 BYOK 加密保存，**不要**写进 `.env.prod`）

安全校验并启动：
```bash
# 安全校验（绝不省略 --no-interpolate --quiet）
docker compose -f docker-compose.prod.yml --env-file .env.prod config --no-interpolate --quiet

# 构建并后台启动（首次构建 Node + Python 约 3~6 分钟）
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build

# 检查容器状态（所有服务应为 Up / healthy）
docker compose -f docker-compose.prod.yml --env-file .env.prod ps

# 检查 Caddy TLS 证书签发与 API 迁移日志
docker compose -f docker-compose.prod.yml --env-file .env.prod logs --tail=50 caddy api
```

### Phase 5：初始化管理员、邀请码与首次全市场数据
1. **核对 Alembic 迁移版本**（应为 `0002_screener_v4_factors (head)`）：
   ```bash
   docker compose -f docker-compose.prod.yml --env-file .env.prod exec api alembic current
   ```
2. **创建首个管理员账号**（不传 `--password` 参数，由终端交互隐藏输入，避免密码进 shell 历史）：
   ```bash
   docker compose -f docker-compose.prod.yml --env-file .env.prod exec -it api \
     python -m finscope.cli create-admin --email <ADMIN_EMAIL> --name "管理员"
   ```
   - 记下输出的 `user_id`（后续若需从本地 SQLite 迁移历史数据会用到）。
3. **生成首批内测邀请码**：
   ```bash
   docker compose -f docker-compose.prod.yml --env-file .env.prod exec api \
     python -m finscope.cli create-invite --created-by <ADMIN_EMAIL> --max-uses 5 --expires-days 30 --note "beta-wave-1"
   ```
4. **首次全市场缓存初始化（二选一）**：
   - **方式 A（推荐，直接在线拉取最新全市场行情+财报+估值+评分）**：
     ```bash
     docker compose -f docker-compose.prod.yml --env-file .env.prod exec worker-market \
       python -c "from finscope.workers.tasks import execute_market_warmup; print(execute_market_warmup(force=True))"
     ```
     预计耗时 60~120 秒；完成后选股榜即覆盖全市场 5,000+ 只股票。
   - **方式 B（可选，导入本地历史 SQLite 缓存与自选股/简报归档）**：
     先从本机 `scp` 上传 `data/finscope.db` 到 `/tmp/finscope-import.db`，然后挂载只读执行迁移脚本并清理临时文件：
     ```bash
     docker compose -f docker-compose.prod.yml --env-file .env.prod run --rm \
       -v /tmp/finscope-import.db:/tmp/finscope.db:ro api \
       python scripts/migrate_sqlite_to_pg.py --sqlite /tmp/finscope.db --owner-user-id <ADMIN_USER_ID>
     rm -f /tmp/finscope-import.db
     ```

---

## 5. 端到端线上验收清单（Phase 6）

全部勾选项通过后，方可宣布正式上线：

### 5.1 传输安全与基础设施
- [ ] `curl -I http://finscope.studio` 返回 `308` / `301` 跳转至 `https://finscope.studio`
- [ ] 浏览器打开 `https://finscope.studio`，HTTPS 锁标识正常（Let's Encrypt 证书有效），前端首页正常渲染
- [ ] `curl -sS https://finscope.studio/api/v1/operations/health` 返回 `200`，JSON 包含 `schema_ready: true`、`app_version: "1.0.0"`，且不泄露任何密钥/DSN
- [ ] 从外网探测 `5432`（Postgres）、`6379`（Redis）、`8000`（FastAPI）均不可达，仅 `22/80/443` 开放
- [ ] `docker stats --no-stream` 检查总内存占用在健康范围内（`< 3.0 GiB`），无 OOM / 反复重启容器

### 5.2 多租户认证与权限隔离
- [ ] `GET https://finscope.studio/api/v1/auth/mode` 返回 `{"auth_required": true, "registration_mode": "invite_only"}`
- [ ] 未登录访问 `GET /api/v1/overview` 或 `/api/v1/operations/runtime-config` 返回 `401`
- [ ] 管理员登录成功，DevTools 确认 Refresh Cookie 带 `HttpOnly`、`Secure`、`SameSite=Lax`；刷新页面或等待 Access Token 过期后能自动无感续期
- [ ] 用邀请码注册一个普通用户账号，验证：
  - 普通用户无法修改全局 Tushare Token（返回 `403`）
  - 普通用户的自选股、研究简报归档、个人评分策略选择与管理员完全隔离

### 5.3 核心业务与 SSE 简报全链路
- [ ] 首页选股榜正常展示全市场股票评分与 3 套策略切换，非全员“观望”；缺失数据字段仍如实标注“未覆盖”
- [ ] 个股详情页正常加载日 K 线、财务/估值面板与风险边界
- [ ] 设置页填入个人 DeepSeek API Key（BYOK AES-256-GCM 加密落库）→ 点击“测试连接”返回成功
- [ ] 触发一只股票的“生成研究简报” → 确认通过 Celery 异步执行且 SSE 进度流实时推送（`enriching → generating → completed`，无卡顿/504 超时）→ 简报正常归档且支持 HTML/PDF 导出
- [ ] 检查 `beat` 日志确认定时任务已装载：`weekday-eod-market-warmup`（工作日 15:40 Asia/Shanghai）与 `recover-stale-research-jobs`（每 10 分钟）

---

## 6. 日常运维、备份与成本护栏（Phase 7）

### 6.1 PostgreSQL 每日定时备份（crontab）
在 `finscope-hk` 配置每日凌晨 03:30 自动逻辑备份并保留最近 7 天：

```bash
cat <<'EOF' > /opt/finscope-backups/backup_pg.sh
#!/usr/bin/env bash
set -euo pipefail
STAMP=$(date +%Y%m%d-%H%M%S)
OUT="/opt/finscope-backups/finscope-${STAMP}.sql.gz"
cd /opt/finscope
docker compose -f docker-compose.prod.yml --env-file .env.prod exec -T postgres \
  pg_dump -U finscope -d finscope | gzip > "${OUT}"
chmod 600 "${OUT}"
find /opt/finscope-backups -name "finscope-*.sql.gz" -mtime +7 -delete
EOF
chmod +x /opt/finscope-backups/backup_pg.sh
(crontab -l 2>/dev/null; echo "30 3 * * * /opt/finscope-backups/backup_pg.sh >> /opt/finscope-backups/backup.log 2>&1") | crontab -
```

恢复演练命令：
```bash
gunzip -c /opt/finscope-backups/<备份文件>.sql.gz | \
  docker compose -f docker-compose.prod.yml --env-file .env.prod exec -T postgres \
  psql -U finscope -d finscope
```

### 6.2 后续版本更新步骤
```bash
cd /opt/finscope
/opt/finscope-backups/backup_pg.sh
git pull --ff-only origin main
docker compose -f docker-compose.prod.yml --env-file .env.prod config --no-interpolate --quiet
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
docker compose -f docker-compose.prod.yml --env-file .env.prod ps
curl -sS https://finscope.studio/api/v1/operations/health
```

### 6.3 Azure 学生额度（$100）保护
- 在 Azure 控制台 → **成本管理 → 成本警报（预算）** 添加两条邮件预警：达到 `$50`（50%）与 `$80`（80%）。
- 本机配置 `Standard_B2als_v2`（约 `$0.0526/h` ≈ `$38/月`），若阶段性不使用（如寒暑假或暂停开发），可在 Azure 控制台对 `finscope-hk` 执行 **「停止（已解除分配 / Deallocate）」**，停止后不再收计算费（仅收少量磁盘与公网 IP 费用，但注意动态公网 IP 解除分配后可能变化，届时需同步更新 Name.com 的 A 记录）。

---

## 7. 实施与交接记录（由 Codex 执行完成后填写）

- **Phase 0 网络与数据源实测结果**（2026-12-21，UTC+8）
  - 保持 Codex 所需的 TUN 开启，按连接绑定 WLAN 源地址，确认选路经过物理网关。ICMP 20 次均超时（100% 未应答），未达到预期，无法据此测量往返延迟。另测 TCP 22，20 次连接全部成功，耗时 90.2–104.4 ms，平均 96.4 ms。SSH 已核实主机名和 Ubuntu 24.04。
  - 香港主机访问腾讯行情 200（0.157 s）、东财财报 200（1.327 s）、新浪资金流 200（0.443 s），均返回有效样本。DeepSeek 未带凭据返回 401（0.252 s）。四项上游连通性门禁通过。
  - Google、Cloudflare 和阿里公共 DNS 均确认根域名及 www 指向目标主机，TTL 300 秒。服务器也已解析到预期地址。Caddy 仅配置根域名。
- **Phase 1 修改文件清单**（已推送至 `origin/main`，提交 `27a7061`）
  - 修改 `Dockerfile`、`docker-compose.prod.yml`、`deploy/nginx.conf`、`.env.prod.example`，新增 `deploy/Caddyfile`、`tests/test_prod_deployment_artifacts.py`。
- **Phase 1 本地契约测试与 Compose 校验输出**
  - P5 和生产部署契约测试合计 12 项通过，加入既有 Celery 部署测试后共 13 项通过。单机及生产 Compose 的 `config --no-interpolate --quiet` 均返回 0。隔离本机缓存与 Docker 用户配置后复验无警告。
- **Phase 3 服务器初始化**
  - 已升级系统，设置 Asia/Shanghai、4 GiB Swap 和 swappiness 10。Docker Engine 29.10.2 与 Compose 插件 5.8.1 已安装。UFW 仅放行 TCP 22、80、443。重新登录后已确认 Docker 权限，服务器检出 `27a7061`。
- **上线期间经负责人确认的补充契约**
  - 首次启动在加载 Alembic 日志配置时出现 `KeyError: 'qualname'`。已授权补齐 `alembic.ini` 两个非根日志器名称，并增加实际加载配置的离线回归测试。修复提交 `8df5c27` 通过 14 项测试与两份 Compose 校验。
  - 生产 Celery 5.7.0 / Kombu 5.7.0 的 Redis 传输层拒绝 redis-py 5.3.1。负责人确认将 `pyproject.toml` 和 `requirements.txt` 的客户端版本范围统一为 `redis>=6.1.0,<7`，同步更新项目虚拟环境并增加离线兼容性测试。Redis 服务端维持 7，队列、数据格式和 API 契约不变。
  - 依赖修复 `9e1886b` 使用 redis-py 6.4.0，通过 pip check、19 项测试及两份 Compose 校验。两个 Worker 均已就绪。
  - 首次预热后策略接口返回 500。源码有 6 个 JSON，安装包内策略和预设均为 0。负责人确认由 `pyproject.toml` 的 package-data 显式收录 `research/strategies/*.json` 和 `agents/presets/*.json`。提交 `5b7fda5` 通过 20 项测试与两份 Compose 校验，wheel 内文件与源码逐字节一致，容器实测 3 套策略、3 个预设，未改评分和 Agent 逻辑。
  - 负责人另行确认发布现有简报前端改动 `38ad8f1`，以 HTML 预览和下载替代 Markdown，PDF 改用原生打印。前端类型检查、lint、156 项单测和构建通过。Edge 样例发现打印先加载空白页，经确认提交 `7d23c17` 修正加载顺序。修复后 31 项相关测试、类型检查、lint 和构建通过。隔离样例实测 HTML 下载、预览、打印调用时正文非空，浏览器可生成 PDF。线上 Nginx 资源校验值与本机构建一致，前端两次更新仅重建 Nginx。
- **Phase 4~6 线上部署与验收结果**
  - 服务器已生成生产配置，文件权限为 600，格式检查和 Compose 静默校验通过。修复日志配置后，数据库迁移到 `0002_screener_v4_factors (head)`。已初始化管理员并生成首批 5 次、30 天邀请码，凭据由当前 Windows 用户的 DPAPI 保护。
  - HTTP 308 跳转 HTTPS，Edge 实测根域名返回 200，登录表单正常渲染。Let's Encrypt YE2 证书有效，TLS 1.3。健康接口 200，schema_ready 为 true，应用版本 1.0.0。认证已启用，仅允许邀请注册。匿名访问 overview 和 runtime-config 均为 401。外网连接 22、80、443 成功，5432、6379、8000 均未连通。
  - 初始化时识别并清除了 Windows 管道为首个管理员密码附加的回车符。Edge 登录与刷新均为 200，刷新 Cookie 具备 HttpOnly、Secure、SameSite=Lax，刷新后已轮换。管理员和首批邀请码密文另存于 Windows 用户主目录的受限目录，避免依赖应用缓存。
  - 普通账号使用独立一次性邀请码注册，未占用首批额度。修改全局 Tushare 配置返回 403，三套策略选择和自选股与管理员隔离，已清理测试自选股。首批邀请码已用 0 次，剩余 5 次。
  - 8 个容器均运行，当前容器重启计数均为 0，无 OOM 标记，静态内存合计约 743 MiB。两个 Worker 均响应 Celery ping。Beat 配置为工作日 15:40（Asia/Shanghai）预热、每 600 秒回收超时任务。已看到回收任务投递并执行成功，工作日预热的定时触发尚未到点。
  - 未配置 Tushare 时，两次预热均报告 5,583 条快照、5,581 条评分记录。独立核查发现日线 0 条，已有评分均为 0 分、中立，三套策略分数列均未覆盖。600519.SH 财报可读，日线和估值未覆盖，免费源单股刷新返回 504，后台同步记录为 provider_request_failed。不能凭预热状态 ready 判定数据验收通过。
  - 2026-12-22（UTC+8）管理员确认在站内保存 Tushare Token 和个人 DeepSeek Key，两项测试通过。数据库仅检查个人密钥的加密标记，未输出凭据。预热首轮只到 11 月 30 日，增量补齐后最新交易日为 2026-12-21，覆盖 65 个交易日、361,972 条日线、5,589 只股票。基础评分记录 5,589 条，三套策略各有 5,583 条有效分数，评级分布覆盖 5 档。
  - Edge 实测榜单可切换三套策略，各显示 50 行。600519.SH 日 K、财报、估值、风险和未覆盖项均正常展示。健康接口为 cache_ready，数据库与接口日线数一致。
  - 模型原始开关关闭，本次验收临时开启，生成 600519.SH 的一份真实简报后已恢复关闭。Celery Worker 接收并完成任务。SSE 为 HTTP 200、text/event-stream，订阅后约 0.25 秒收到 enriching、1.38 秒收到 generating、33.72 秒收到 completed，未遇到 504。管理员读取归档返回 200 且快照有效，普通账号访问该任务和归档均返回 404。
  - 真实归档在 Edge 可预览并下载 HTML。验收捕获打印调用时的非空正文，再由无头浏览器按 A4 打印生成 720,206 字节的有效 PDF。未操作人工打印对话框。修复打印顺序后完整前端测试复跑 39 个文件 156 项通过。
  - 验收后 8 个容器内存快照合计约 1.07 GiB，无重启和 OOM。保留测试普通账号用于隔离复验。第 7 节为本地交接记录，未随部署推送。
- **遗留风险 / 待用户确认项**
  - ICMP 未应答，直连延迟使用 TCP 22 实测作参考。尚未在实际 15:40 验证定时触发。免费源单股刷新曾超时，配置 Tushare 后的日线和评分验收通过全市场预热完成。
  - **Phase 6 待验收，负责人于 2026-12-22 确认暂时保留现状。** 002717.SZ、002731.SZ、301139.SZ、601059.SH、601198.SH、688121.SH 仅有 1–27 条日线，覆盖率为 0，技术、财务、估值分项均缺失。三套策略分数均未覆盖，榜单仍回退显示“0 分／中立”，不得视为有效评级或低风险结论。已从有效评分数中扣除这 6 只。后续应复验零覆盖且分项全空时分数和评级均显示“未覆盖”，同时保留有真实分项的有效零分。按负责人要求，本次未改榜单、评分引擎或数据库记录。
  - 生产服务已部署可访问。第 5.3 节的缺失数据展示仍待验收，暂不宣布全量验收通过。
