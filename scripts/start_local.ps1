# Start SpriteOS on this computer: three windows, then http://localhost:5173
$root = Split-Path -Parent $PSScriptRoot

function Start-Part($folder, $command) {
    Start-Process powershell -WorkingDirectory (Join-Path $root $folder) -ArgumentList "-NoExit", "-Command", $command
}

if (-not (Test-Path "$root\web\node_modules")) { npm ci --prefix "$root\web" }
Start-Part "sprite-runtime" "uv run uvicorn app.main:app --port 8080"
Start-Part "control-plane" "uv run uvicorn app.main:app --port 8090"
Start-Part "web" "npm run dev"
Write-Host "Open http://localhost:5173 in a few seconds."
