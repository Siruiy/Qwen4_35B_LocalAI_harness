param(
  [Parameter(Mandatory=$true)][ValidateRange(1,65535)][int]$Port,
  [Parameter(Mandatory=$true)][ValidateRange(1,2147483647)][int]$PidToStop
)
$ErrorActionPreference = 'Stop'
$listener = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue |
  Where-Object { $_.OwningProcess -eq $PidToStop }
if (-not $listener) { exit 0 }
$proc = Get-Process -Id $PidToStop -ErrorAction Stop
if ($proc.ProcessName -notmatch 'llama-server') {
  [Console]::Error.WriteLine('Refusing to stop unexpected process: ' + $proc.ProcessName)
  exit 5
}
Stop-Process -Id $PidToStop -Force -ErrorAction Stop
for ($i = 0; $i -lt 40; $i++) {
  Start-Sleep -Milliseconds 250
  $stillListening = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue |
    Where-Object { $_.OwningProcess -eq $PidToStop }
  if (-not $stillListening) { exit 0 }
}
[Console]::Error.WriteLine('Process still owns the requested listener.')
exit 6
