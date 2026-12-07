#Requires -RunAsAdministrator
# Stops pulseiq-agents (cleanly) and removes the Windows service. Leaves the folder, settings and
# logs as they are. Run from an ELEVATED PowerShell.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$python = Join-Path $root '.venv\Scripts\python.exe'

$service = Get-Service -Name 'pulseiq-agents' -ErrorAction SilentlyContinue
if (-not $service) { Write-Output 'pulseiq-agents is not installed.'; return }
if ($service.Status -ne 'Stopped') {
    Stop-Service -Name 'pulseiq-agents'
    $service.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(60))
}

Set-Location $root
& $python (Join-Path $PSScriptRoot 'pulseiq_agents_service.py') remove
if ($LASTEXITCODE -ne 0) { throw "remove failed (exit code $LASTEXITCODE)" }
