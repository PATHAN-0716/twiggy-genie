$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
uv sync --frozen
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
uv run --frozen uvicorn twiggy.main:app --host 127.0.0.1 --port 8000
