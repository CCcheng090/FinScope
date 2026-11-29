# 部署与运维

FinScope 是单节点、SQLite 本地缓存的研究辅助系统。它不执行自动交易；沪深 300（HS300）已支持用户显式同步成分目录并扫描已有 SQLite 缓存，后台全量数据刷新与定时自动扫描尚未接通，当前自动任务只处理已启用的自选股缓存。

## 首次启动

1. 复制安全模板：`Copy-Item .env.example .env`。
2. 只在 `.env` 填入自己申请的 `TUSHARE_TOKEN` 或 `LLM_API_KEY`；不要提交、截图或粘贴这些值。默认 `FINSCOPE_LLM_ENABLED=false`，不配置密钥也可使用本地缓存功能。
3. 只用不会展开环境变量的方式校验 Compose：

```powershell
docker compose config --no-interpolate --quiet
```

不带这两个参数的 config 校验会展开环境变量，可能把 interpolated secrets 显示在终端或日志中，因此禁止用于含真实 `.env` 的部署验收。

4. 构建并启动：`docker compose up -d --build`（多阶段构建自动打包 `web/dist`，由 FastAPI 同源托管前端与 `/api/v1` 接口）。
5. 用 `docker compose ps` 查看 `web` 与 `scheduler` 都已运行；浏览器访问 `http://localhost:8000`（健康接口 `http://localhost:8000/api/v1/operations/health`）。若要从局域网访问，开放主机的 TCP 8000 端口，并使用 `http://<主机IP>:8000`；只应在受信任网络中这样做。

停止服务使用 `docker compose down`；只停止而保留容器可用 `docker compose stop`，重新启动使用 `docker compose start`。数据保存在命名卷 `finscope-data`，`down` 不会删除它；只有显式执行带 `-v` 的命令才会删除数据卷。

## 调度、状态与健康检查

`scheduler` 在工作日 **18:00 Asia/Shanghai** 触发。它的范围是 `watchlist_cache`：仅对已启用自选股的 SQLite 日线缓存作确定性评分和站内通知，不请求 Tushare、AKShare、LLM 或任何网络。Compose 已设置 `network_mode: none` 并强制关闭 LLM。

可在项目目录运行离线健康检查：

```powershell
python -m finscope.cli health
```

它输出不含凭据的 JSON，包含本地 schema 是否就绪、数据库路径、日线数量、最新缓存时间、最新调度任务的状态/范围/日期/安全错误码，以及状态分类。`no_cache` 是正常的新库状态，退出码为 0；只有本地数据库或 schema 无法读取时才返回非零。该命令不调用提供方、LLM 或网络。

## 失败、重试与过期租约

调度台账只保存安全错误码，不记录原始异常或密钥。缓存缺失或过期会被标记为跳过，不会联网补数。失败任务不会被定时器无限重试；先修复缓存或本地存储，再在受控环境执行 `python -m finscope.cli scheduler --run-once --retry-failed` 明确重试。该命令只访问缓存，失败时打印安全 JSON 并返回非零退出码；`--retry-failed` 不能脱离 `--run-once` 使用。运行中任务的默认 stale lease 为 30 分钟，超时后才允许一个新的执行者接管；正常的运行中任务不会被并发重复执行。可在 `.env` 以 `SCHEDULED_SCAN_STALE_LEASE_MINUTES` 和 `SCHEDULED_SCAN_CACHE_MAX_AGE_DAYS` 调整边界，修改后运行 `docker compose up -d` 使其生效。

## 备份与恢复（backup / restore）SQLite 命名卷

先停止两个服务，保证复制到的是一致的 SQLite 文件。先用 `docker volume ls` 找到实际卷名（Compose 通常会添加项目名前缀），以下用 `<finscope-volume>` 代替：

```powershell
docker compose stop
New-Item -ItemType Directory -Force backups
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
docker run --rm -v <finscope-volume>:/data -v "${PWD}\backups:/backup" alpine:3.20 sh -c "cp /data/finscope.db /backup/finscope-$timestamp.db"
docker compose start
```

恢复时同样先 `docker compose stop`，保留一份当前备份，然后把确认过的备份复制为 `/data/finscope.db`：

```powershell
docker run --rm -v <finscope-volume>:/data -v "${PWD}\backups:/backup" alpine:3.20 sh -c "cp /backup/<备份文件名>.db /data/finscope.db"
docker compose start
python -m finscope.cli health
```

## 更新与迁移

更新代码后依次执行 `docker compose down`、`docker compose up -d --build`、`docker compose ps` 和健康检查。启动时 SQLiteRepository 会以兼容方式创建新增表和列；仍应在更新前备份命名卷。若 health 返回 `local_database_error`，停止服务、从备份恢复或检查卷权限，切勿通过删除数据卷来掩盖问题。

## 系统边界

- SQLite 仅适合单节点部署；不要让多个独立主机同时挂载同一个数据库卷。
- 没有覆盖的数据必须保持“未覆盖/数据缺失”，不能被解释成没有风险。
- 简报仅供研究，不构成投资建议；系统没有下单、交易或自动交易能力。
