# 1-command local launcher for SpriteOS (opens Runtime :8080, Control Plane :8090, HUD :5173)
$root = Split-Path -Parent $PSScriptRoot
Write-Host "Starting SpriteOS locally..." -ForegroundColor Green

Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\sprite-runtime'; uv run uvicorn app.main:app --host 127.0.0.1 --port 8080 --reload"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\control-plane'; uv run uvicorn app.main:app --host 127.0.0.1 --port 8090 --reload"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$root\web'; npm run dev"

Start-Sleep -Seconds 3
Write-Host "SpriteOS Desktop HUD: http://localhost:5173" -ForegroundColor Cyan
Write-Host "Verify anytime with:  python '$root\scripts\judge_verify.py'" -ForegroundColor Yellow
