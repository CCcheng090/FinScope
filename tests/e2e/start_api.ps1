$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$env:PYTHONPATH = (Join-Path $projectRoot 'src')
$env:FINSCOPE_ENV = 'test'
$env:FINSCOPE_DATABASE_PATH = (Join-Path $projectRoot '.tmp-e2e\finscope-e2e.sqlite3')
$env:FINSCOPE_LLM_ENABLED = 'false'
$env:TUSHARE_TOKEN = ''
$env:LLM_API_KEY = ''

Set-Location $projectRoot
python (Join-Path $PSScriptRoot 'seed_database.py')
python -m uvicorn finscope.api.main:create_app --factory --host 127.0.0.1 --port 8000
