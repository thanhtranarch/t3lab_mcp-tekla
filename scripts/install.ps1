<#
.SYNOPSIS
  Install T3Lab Tekla MCP: the bridge and the Tekla agents (one per Tekla Structures version, 2023-2026) into
  %APPDATA%\T3LabTekla, and the server into the AI apps on this PC (register_mcp.py).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -Source dist\T3LabTekla.zip
  powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -Clients claude-desktop,cursor

  No -Source: the latest release is downloaded from GitHub. Nothing goes into Tekla's own folders and no restart is
  needed: the bridge starts the agent that matches the running Tekla Structures when an AI app first calls a tool.
#>
param(
    [string]$Source = "",
    [string]$Python = "",
    [string]$Clients = "all",
    [switch]$NoRegister
)

$ErrorActionPreference = "Stop"
$env:PYTHONPATH = ""   # pyRevit's PYTHONPATH breaks other interpreters
$url = "https://github.com/thanhtranarch/t3lab_mcp-tekla/releases/latest/download/T3LabTekla.zip"

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }

# ---------------------------------------------------------------- python
if (-not $Python) {
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) { $Python = (& py -3 -c "import sys; print(sys.executable)").Trim() }
    else {
        $p = Get-Command python -ErrorAction SilentlyContinue
        if ($p) { $Python = $p.Source }
    }
}
if (-not $Python -or -not (Test-Path $Python)) { throw "Python 3.8+ not found. Install it from python.org, then run this again." }
Step "Python: $Python"

# ---------------------------------------------------------------- package
$tmp = Join-Path $env:TEMP ("t3labtekla_" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force $tmp | Out-Null
$zip = $Source
if (-not $zip) {
    $zip = Join-Path $tmp "T3LabTekla.zip"
    Step "Download $url"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
}
if (-not (Test-Path $zip)) { throw "Package not found: $zip" }
Expand-Archive -Path $zip -DestinationPath $tmp -Force

# ---------------------------------------------------------------- bridge + agents
$data = Join-Path $env:APPDATA "T3LabTekla"
Step "Bridge and agents -> $data"
New-Item -ItemType Directory -Force $data | Out-Null
Get-Process T3LabTekla -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
$agentDir = Join-Path $data "agent"
if (Test-Path $agentDir) { Remove-Item $agentDir -Recurse -Force }
Copy-Item (Join-Path $tmp "T3LabTekla\*") $data -Recurse -Force
Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue

# ---------------------------------------------------------------- AI apps
if (-not $NoRegister) {
    Step "Register t3lab-tekla-mcp ($Clients)"
    & $Python -I (Join-Path $data "register_mcp.py") --bridge (Join-Path $data "bridge.py") --python $Python --clients $Clients
    if ($LASTEXITCODE -eq 3) { Write-Warning "Claude Desktop is running: quit it (tray icon > Quit) and run this again to add it there." }
}

Step "Done. Open a model in Tekla Structures, then: $Python -I `"$data\bridge.py`" status"
