Set-Location $PSScriptRoot
Remove-Item -ErrorAction SilentlyContinue proxy_test_out.log, proxy_test_err.log
$p = Start-Process -FilePath '..\.venv-chat\Scripts\python.exe' `
    -ArgumentList '-u','test_chat_proxy_local.py' `
    -RedirectStandardOutput 'proxy_test_out.log' `
    -RedirectStandardError  'proxy_test_err.log' `
    -PassThru -WindowStyle Hidden
Write-Output ("PID=" + $p.Id)
$p.Id | Out-File -Encoding ascii proxy_test_pid.txt
