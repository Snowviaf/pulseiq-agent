# Evidence for the S0 card's service checks. Run from an ELEVATED PowerShell on the box.
#
#   .\check-service.ps1              check 1: present, running, start type automatic; health answers
#   .\check-service.ps1 -EndProcess  check 3: ends the service's process (as Task Manager does) and
#                                    times how long Windows takes to start it again (must be < 60 s)
#   check 2 (restart the server): after the restart, run .\check-service.ps1 again.
#
# Send the whole output back. -Port is the service's HTTP port: 6220 on staging, 6120 on live.
param([switch]$EndProcess, [int]$Port = 6220)
$ErrorActionPreference = 'Stop'

function Show-Service {
    $s = Get-CimInstance Win32_Service -Filter "Name='pulseiq-agents'"
    if (-not $s) { throw 'pulseiq-agents is not installed.' }
    [pscustomobject]@{ Name = $s.Name; State = $s.State; StartMode = $s.StartMode; ProcessId = $s.ProcessId }
}

function Test-Health {
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Uri "http://localhost:$Port/health" -TimeoutSec 5
        "GET /health -> $($r.StatusCode) $($r.Content)"
    } catch { "GET /health -> no answer ($($_.Exception.GetType().Name))" }
}

$before = Show-Service
$before | Format-List
Test-Health
if (-not $EndProcess) { return }

if ($before.State -ne 'Running' -or -not $before.ProcessId) { throw 'The service is not running.' }
Write-Output "Ending process $($before.ProcessId) at $(Get-Date -Format o)"
Stop-Process -Id $before.ProcessId -Force
$clock = [Diagnostics.Stopwatch]::StartNew()
do {
    Start-Sleep -Seconds 1
    $now = Show-Service
} until (($now.State -eq 'Running' -and $now.ProcessId -and $now.ProcessId -ne $before.ProcessId) -or $clock.Elapsed.TotalSeconds -ge 90)
$clock.Stop()
$now | Format-List
if ($now.State -eq 'Running' -and $now.ProcessId -ne $before.ProcessId) {
    Write-Output ("Running again as process {0} after {1:N0} s (card check 3 needs under 60 s)" -f $now.ProcessId, $clock.Elapsed.TotalSeconds)
    Start-Sleep -Seconds 5
    Test-Health
} else {
    Write-Output 'NOT running again after 90 s: card check 3 FAILED'
}
