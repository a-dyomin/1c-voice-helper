$ErrorActionPreference = "Stop"

Set-Location $PSScriptRoot
python -m pip install -e .
python -m uvicorn app.main:app --host 0.0.0.0 --port 8200 --app-dir backend

