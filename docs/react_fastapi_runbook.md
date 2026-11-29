# React + FastAPI 本地运行手册

React 工作台与 FastAPI 复用现有 SQLite、确定性评分、风险控制、缓存扫描和研究归档。页面加载、导航、重载和查看历史只执行 GET；只有显式点击“强制刷新数据”“生成深度研究简报”“手动运行缓存扫描”或提醒操作时才会发送 POST。

## 快速启动

以下命令均在项目根目录执行。首次安装 Python 依赖：

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -e .
```

安装前端锁定依赖：

```powershell
Set-Location web
npm ci
Set-Location ..
```

不要把密钥写进前端环境变量。需要真实 Provider 或 LLM 时，只在项目根目录的 `.env` 中配置后端密钥；不要提交、打印或截图该文件。没有密钥时仍可读取 SQLite 缓存，显式刷新和简报操作会返回安全的“未配置”状态。

打开第一个 PowerShell 窗口，在项目根目录启动 FastAPI：

```powershell
.venv\Scripts\Activate.ps1
python -m uvicorn finscope.api.main:create_app --factory --host 127.0.0.1 --port 8000
```

打开第二个 PowerShell 窗口启动 React：

```powershell
Set-Location web
npm run dev -- --host 127.0.0.1 --port 5173
```

浏览器访问 `http://127.0.0.1:5173`。FastAPI 健康接口为 `http://127.0.0.1:8000/api/v1/operations/health`。

## API 地址与代理

前端默认使用同源基址 `/api/v1`。本地开发时，Vite 把 `/api` 代理到 `http://127.0.0.1:8000`，因此刷新 React 页面不会跨域，也不会改变请求语义。

若前后端必须分开部署，可在 `web/.env.local` 设置：

```text
VITE_API_BASE_URL=http://127.0.0.1:8000/api/v1
```

`VITE_*` 会被打包进浏览器资源，只能放公开配置，严禁放 Tushare、DeepSeek 或其他密钥。生产环境优先由反向代理提供同源静态文件，并将 `/api` 转发到 FastAPI；同时为 React 路由配置 `index.html` 回退。当前仓库没有把 Vite 开发服务器当作生产服务器。

## 验收命令

后端 API 边界测试：

```powershell
.venv\Scripts\python -m pytest tests/api --basetemp="$env:TEMP\finscope-pytest-api" -q
```

完整 Python 回归：

```powershell
.venv\Scripts\python -m pytest --basetemp="$env:TEMP\finscope-pytest" -q
.venv\Scripts\python -m compileall -q src
.venv\Scripts\python -m pip check
```

前端验收：

```powershell
Set-Location web
npm test -- --run
npm run typecheck
npm run lint
npm run build
npm run test:e2e
```

Playwright E2E 使用一次性 `.tmp-e2e/finscope-e2e.sqlite3`，强制关闭 Tushare 与 LLM，并通过 Vite 代理连接受控 FastAPI。它验证初始加载、导航和重载无 POST，窄屏股票代码与风险限定语可读，以及缓存扫描仅在点击后发送 POST；不会请求真实 Provider 或 LLM。本机 E2E 默认使用 `C:\Program Files\Google\Chrome\Application\chrome.exe`。

## Docker 单容器交付

生产或一体化运行可直接通过多阶段 `Dockerfile` 构建前端 `web/dist` 并由 FastAPI 在 `8000` 端口同源托管（环境变量 `FINSCOPE_STATIC_DIR=/app/web/dist`），详见 `docs/deployment_operations.md`。

## 运行边界

- GET 只读 SQLite 或冻结归档，不触发 Provider、LLM 或缓存扫描。
- 强制刷新只允许由对应 POST 明确触发；可能访问已配置 Provider。
- 生成简报只允许由对应 POST 明确触发；可能调用已启用的 LLM。
- 缓存扫描只读取 SQLite，不联网，也不调用 LLM。
- 沪深 300 已支持用户显式点击后同步成分目录，并只扫描已有 SQLite 缓存；后台全量数据刷新与定时自动扫描仍未接通。“缓存覆盖 N/300”表示本地可评分范围，不代表其余股票低分或无风险。
- “未发现已验证硬风险”不等于“无风险”，数据缺失和来源不可用必须保留限定语。
