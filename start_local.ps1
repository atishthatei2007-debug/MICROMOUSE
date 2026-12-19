$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$env:PYTHONPATH = Join-Path $root "backend"

Write-Host "Starting Micromouse Lab Backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
$backendProc = Start-Process -FilePath "python" `
  -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" `
  -WorkingDirectory $root `
  -PassThru `
  -NoNewWindow

Write-Host "Starting Micromouse Lab Frontend on http://127.0.0.1:5173 ..." -ForegroundColor Cyan
$frontendProc = Start-Process -FilePath "npm.cmd" `
  -ArgumentList "run", "dev", "--", "--host", "127.0.0.1", "--port", "5173" `
  -WorkingDirectory (Join-Path $root "frontend") `
  -PassThru `
  -NoNewWindow

Write-Host "Micromouse Lab is running at http://127.0.0.1:5173/" -ForegroundColor Green
Write-Host "Press Ctrl+C to stop both servers." -ForegroundColor Yellow

try {
  Wait-Process -Id $backendProc.Id, $frontendProc.Id
} finally {
  Stop-Process -Id $backendProc.Id, $frontendProc.Id -Force -ErrorAction SilentlyContinue
}
