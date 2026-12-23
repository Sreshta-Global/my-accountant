# Removes the My Accountant Tally connector from this PC (run as Administrator). Tally itself is not touched.
$ErrorActionPreference = 'Stop'
$TaskName = 'My Accountant Tally Connector'
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force -Path (Join-Path $env:ProgramData 'MyAccountantTally') -ErrorAction SilentlyContinue
Write-Host 'Removed. Also withdraw its key under Connect > Tally in My Accountant.'
