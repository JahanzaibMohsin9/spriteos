# Turnkey Fly.io Sprite + Control Plane deployment script (run AFTER `fly auth login`)
param(
  [string]$SpriteName = "spriteos-personal",
  [string]$ControlPlaneApp = "spriteos-control-plane"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

Write-Host "=== 1. Verifying flyctl auth ===" -ForegroundColor Cyan
fly auth whoami

Write-Host "=== 2. Creating persistent Fly.io Sprite: $SpriteName ===" -ForegroundColor Cyan
fly sprites create $SpriteName 2>$null; if ($LASTEXITCODE -ne 0) { Write-Host "Sprite already exists, continuing..." }

Write-Host "=== 3. Listing attached zero-secret connectors ===" -ForegroundColor Cyan
fly sprites connectors list -s $SpriteName

Write-Host "=== 4. Uploading sprite-runtime & creating Golden Checkpoint v0 ===" -ForegroundColor Cyan
Write-Host "Run inside Sprite or push repo:" -ForegroundColor Yellow
Write-Host "  fly sprites exec -s $SpriteName -- bash -lc 'git clone <YOUR_PUBLIC_REPO_URL> /workspace && bash /workspace/scripts/deploy_sprite.sh'"
Write-Host "  fly sprites checkpoint create -s $SpriteName --comment 'Golden clean SpriteOS baseline (v0)'"

Write-Host "=== 5. Deploying isolated Control Plane (holds SPRITES_CONTROL_TOKEN outside Sprite) ===" -ForegroundColor Cyan
Write-Host "  cd '$root\control-plane'"
Write-Host "  fly secrets set SPRITES_CONTROL_TOKEN=<YOUR_TOKEN> SPRITE_RUNTIME_URL=https://<YOUR_SPRITE_URL>"
Write-Host "  fly deploy"

Write-Host "=== 6. Deploy web/ to Vercel Edge (<1s cold load) ===" -ForegroundColor Cyan
Write-Host "  Set VITE_RUNTIME_URL=https://<YOUR_SPRITE_URL> and VITE_CONTROL_PLANE_URL=https://$ControlPlaneApp.fly.dev"
