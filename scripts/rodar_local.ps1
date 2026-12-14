# Uso (na pasta do projeto):  powershell -ExecutionPolicy Bypass -File scripts\rodar_local.ps1
# Cria o ambiente virtual (se preciso), instala as dependências e sobe o demo em http://localhost:8000
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\pip install -q -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python -m uvicorn app.main:criar_app --factory --port 8000
