# Removes the My Accountant Tally connector from this PC (run as Administrator). Tally itself is not touched.
$ErrorActionPreference = 'Stop'
$TaskName = 'My Accountant Tally Connector'
# Stop the connector if it is running: unregistering the task does not end a copy already running, and an old copy
# left running keeps polling (and reporting its old version) beside the new one
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
try {
    Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction Stop |
        Where-Object { $_.CommandLine -like '*MyAccountantTally*connector.ps1*' -and $_.ProcessId -ne $PID } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
} catch {}
Start-Sleep -Seconds 1
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Remove-NetFirewallRule -DisplayName 'My Accountant: Tally XML port, this PC only' -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force -Path (Join-Path $env:ProgramData 'MyAccountantTally') -ErrorAction SilentlyContinue
Write-Host 'Removed. Also withdraw its key under Connect > Tally in My Accountant.'
