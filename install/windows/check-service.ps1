# Evidence for the S0 card's service checks. Run from an ELEVATED PowerShell on the box.
#
#   .\check-service.ps1              check 1: present, running, start type automatic; health answers
#   .\check-service.ps1 -EndProcess  check 3: ends the service's process (as Task Manager does) and
#                                    times how long until GET /health answers 200 again (must be < 60 s).
#                                    The service state alone is not enough: pywin32 reports Running
#                                    before the API has started (X55).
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
        $r = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 5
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
$runningAfter = $null   # seconds until the service is Running again as a new process
$answeringAfter = $null # seconds until GET /health answers 200 again: card check 3 is judged on this
# 127.0.0.1, not localhost: the API listens on IPv4 (Server:Host 0.0.0.0), and localhost may try IPv6
# first. A refused call takes about 2 s on Windows, so the time printed can be up to about 2 s late.
while ($clock.Elapsed.TotalSeconds -lt 90) {
    $now = Show-Service
    if ($null -eq $runningAfter -and $now.State -eq 'Running' -and $now.ProcessId -and $now.ProcessId -ne $before.ProcessId) {
        $runningAfter = $clock.Elapsed.TotalSeconds
        Write-Output ("State Running again as process {0} after {1:N1} s" -f $now.ProcessId, $runningAfter)
    }
    if ($null -ne $runningAfter) {
        try {
            $r = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 5
            if ($r.StatusCode -eq 200) { $answeringAfter = $clock.Elapsed.TotalSeconds; break }
        } catch { }
    }
    Start-Sleep -Milliseconds 250
}
$clock.Stop()
Show-Service | Format-List
if ($null -ne $answeringAfter) {
    Write-Output ("GET /health answering again after {0:N1} s (state Running after {1:N1} s)" -f $answeringAfter, $runningAfter)
}
if ($null -ne $answeringAfter -and $answeringAfter -lt 60) {
    Write-Output ("Card check 3 PASSED: answering again after {0:N1} s, under 60 s" -f $answeringAfter)
} elseif ($null -ne $answeringAfter) {
    Write-Output ("Card check 3 FAILED: answering again only after {0:N1} s, not under 60 s" -f $answeringAfter)
} elseif ($null -ne $runningAfter) {
    Write-Output ("Card check 3 FAILED: state Running after {0:N1} s, but GET /health did not answer 200 within 90 s" -f $runningAfter)
} else {
    Write-Output 'Card check 3 FAILED: not running again within 90 s'
}
