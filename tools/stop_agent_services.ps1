param([switch]$Elevated)
$ErrorActionPreference = 'Stop'
$ports = @(3000, 8080)
$needsElevation = $false
foreach ($port in $ports) {
    $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
    foreach ($listener in $listeners) {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $($listener.OwningProcess)" -ErrorAction SilentlyContinue
        if (-not $proc) { Write-Host "PID $($listener.OwningProcess) on ${port}: process details unavailable; skipped."; continue }
        $isTarget = if ($port -eq 8080) {
            $proc.Name -ieq 'llama-server.exe' -and $proc.CommandLine -match 'qwen4-35b|Qwen4-35B'
        } else {
            $proc.Name -match '^python(w)?\.exe$' -and $proc.CommandLine -match 'agent\.web\.app'
        }
        if (-not $isTarget) { Write-Host "Port $port belongs to unrelated process '$($proc.Name)' (PID $($proc.ProcessId)); skipped."; continue }
        try {
            Stop-Process -Id $proc.ProcessId -Force -ErrorAction Stop
            Write-Host "Stopped $($proc.Name), PID $($proc.ProcessId), port $port"
        } catch {
            if ($_.Exception.Message -match 'denied|拒绝访问|access') { $needsElevation = $true }
            else { Write-Host "Failed to stop PID $($proc.ProcessId): $($_.Exception.Message)" }
        }
    }
}
if ($needsElevation) {
    Write-Host 'Requesting administrator permission to stop remaining LocalAI service(s)...'
    try {
        $elevated = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',"$PSCommandPath",'-Elevated')
        if ($elevated.ExitCode -ne 0) { exit $elevated.ExitCode }
    } catch {
        Write-Host 'UAC was cancelled or elevation could not start.'
        exit 2
    }
}
$remaining = @()
foreach ($port in $ports) {
    foreach ($listener in @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)) {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $($listener.OwningProcess)" -ErrorAction SilentlyContinue
        if ($proc -and (($port -eq 8080 -and $proc.Name -ieq 'llama-server.exe' -and $proc.CommandLine -match 'qwen4-35b|Qwen4-35B') -or ($port -eq 3000 -and $proc.Name -match '^python(w)?\.exe$' -and $proc.CommandLine -match 'agent\.web\.app'))) {
            $remaining += "port $port PID $($proc.ProcessId)"
        }
    }
}
if ($remaining.Count) { Write-Host ('Still running: ' + ($remaining -join ', ')); exit 1 }
