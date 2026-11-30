param([int]$Seconds = 0, [int]$Padding = 0)
Set-Location $PSScriptRoot
if ($Seconds -gt 0) { Start-Sleep $Seconds }
# leftover padded sleeps from previous polls still waiting to run? pad by
# summing them
if ($Padding -gt 0) { Start-Sleep $Padding }
$pidfile = Join-Path $PSScriptRoot 'proxy_test_pid.txt'
$procId = [int](Get-Content $pidfile -ErrorAction SilentlyContinue)
if ($procId) {
  $p = Get-Process -Id $procId -ErrorAction SilentlyContinue
  if ($p) { 'STATUS: RUNNING' } else { 'STATUS: EXITED' }
} else { 'STATUS: NO PID FILE' }
'--- stdout (tail 40) ---'
if (Test-Path proxy_test_out.log) { Get-Content proxy_test_out.log -Tail 40 } else { '(none)' }
'--- stderr (tail 40) ---'
if (Test-Path proxy_test_err.log) { Get-Content proxy_test_err.log -Tail 40 } else { '(none)' }
