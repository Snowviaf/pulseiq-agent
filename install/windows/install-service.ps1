#Requires -RunAsAdministrator
# Registers pulseiq-agents as a Windows service (pywin32). Run from an ELEVATED PowerShell, after
# `uv sync --frozen` in the service's folder. See docs/install-guide.md, section "Windows service".
#
# Start type automatic; Windows restarts it 10 seconds after every unexpected end, however many.
# Does not start it: `Start-Service pulseiq-agents` when appsettings.json is ready.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$python = Join-Path $root '.venv\Scripts\python.exe'

if (Get-Service -Name 'pulseiq-agents' -ErrorAction SilentlyContinue) {
    throw "pulseiq-agents is already installed. Run remove-service.ps1 first, then this again."
}
if (-not (Test-Path $python)) {
    throw "No virtual environment at $root\.venv. Run 'uv sync --frozen' in $root first."
}

Set-Location $root
& $python (Join-Path $PSScriptRoot 'pulseiq_agents_service.py') install
if ($LASTEXITCODE -ne 0) { throw "install failed (exit code $LASTEXITCODE)" }
Get-Service -Name 'pulseiq-agents' | Select-Object Name, DisplayName, Status, StartType | Format-List
