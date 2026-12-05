$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

# Load .env into current process
if (Test-Path ".env") {
    Get-Content ".env" | ForEach-Object {
        if ($_ -match "^\s*([^#][^=]+)=(.*)$") {
            [Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim(), "Process")
        }
    }
}

$env:PYTHONPATH = "$Root;$Root\schemas"
$env:DATABASE_URL = "sqlite:///./ideon_gateway.db"
$env:REDIS_URL = "redis://localhost:6379/0"
$env:GATEWAY_URL = "http://localhost:8000"
$env:ORCHESTRATOR_URL = "http://localhost:8001"
$env:TOOL_LAYER_URL = "http://localhost:8002"
$env:KB_URL = "http://localhost:8003"
$env:AGENTS_URL = "http://localhost:8004"
$env:SCORER_URL = "http://localhost:8005"
$env:VERDICT_URL = "http://localhost:8006"
$env:AGENTOPS_URL = "http://localhost:8007"
$env:SCOUTS_URL = "http://localhost:8008"

$services = @(
    @{ Name = "gateway";      Module = "services.gateway.src.main:app";      Port = 8000 },
    @{ Name = "orchestrator"; Module = "services.orchestrator.src.main:app"; Port = 8001 },
    @{ Name = "kb";           Module = "services.kb.src.main:app";           Port = 8003 },
    @{ Name = "agents";       Module = "services.agents.src.main:app";       Port = 8004 },
    @{ Name = "scorer";       Module = "services.scorer.src.main:app";       Port = 8005 },
    @{ Name = "verdict";      Module = "services.verdict.src.main:app";      Port = 8006 },
    @{ Name = "agentops";     Module = "services.agentops.src.main:app";     Port = 8007 },
    @{ Name = "scouts";       Module = "services.scouts.src.main:app";       Port = 8008 }
)

foreach ($svc in $services) {
    Start-Process -NoNewWindow -FilePath "python" -ArgumentList "-m", "uvicorn", $svc.Module, "--host", "0.0.0.0", "--port", $svc.Port
}

# tool-layer has a hyphen so run from its directory
Start-Process -NoNewWindow -WorkingDirectory "$Root\services\tool-layer" -FilePath "python" -ArgumentList "-m", "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8002"

# React UI (Vite)
Start-Process -NoNewWindow -WorkingDirectory "$Root\services\ui" -FilePath "cmd.exe" -ArgumentList "/c", "npm run dev -- --port 5173"

Write-Host "Ideon services running on ports 8000-8008 and UI on http://localhost:5173"
while ($true) { Start-Sleep -Seconds 60 }
