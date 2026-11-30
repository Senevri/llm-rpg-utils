Set-Location (Join-Path $PSScriptRoot '..')
Remove-Item -ErrorAction SilentlyContinue tests\env_test.log, tests\env.err
$env:PYTHONUNBUFFERED = '1'
$cmd = 'start /b .venv-chat\Scripts\python.exe chat_proxy.py --target 127.0.0.1:8123 --https-port 44399 > tests\env_test.log 2> tests\env.err'
Start-Process -FilePath cmd.exe -ArgumentList '/c', $cmd -WindowStyle Hidden
Start-Sleep 6
'--- log ---'
if (Test-Path tests\env_test.log) { Get-Content tests\env_test.log -Tail 30 } else { '(no log)' }
'--- err ---'
if (Test-Path tests\env.err) { Get-Content tests\env.err -Tail 30 } else { '(no err)' }
'--- procs ---'
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'chat_proxy\.py' } |
    ForEach-Object { '{0}  {1}' -f $_.ProcessId, $_.CommandLine }
'--- port 44399 ---'
netstat -ano | Select-String ':44399.*LISTENING'
