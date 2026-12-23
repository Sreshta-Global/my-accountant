# Installs the My Accountant Tally connector on this PC (run in PowerShell "as Administrator").
#   .\install.ps1 -Key mak_xxxxxxxx                       (Tally on this PC, port 9000)
#   .\install.ps1 -Key mak_xxxxxxxx -TallyUrl http://192.168.1.20:9000   (Tally on another office PC)
# It copies the connector to C:\ProgramData\MyAccountantTally and starts it now and at every start-up
# (a Windows scheduled task running in the background, restarted if it ever stops).
param(
    [Parameter(Mandatory = $true)][string]$Key,
    [string]$TallyUrl = 'http://localhost:9000',
    [string]$Server = '__SERVER_URL__'
)
$ErrorActionPreference = 'Stop'
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Please run PowerShell as Administrator (right-click > Run as administrator) and try again.'
}
$Dest = Join-Path $env:ProgramData 'MyAccountantTally'
$TaskName = 'My Accountant Tally Connector'
New-Item -ItemType Directory -Force -Path $Dest | Out-Null
Copy-Item -Force -Path (Join-Path $PSScriptRoot 'connector.ps1') -Destination $Dest
@{ server = $Server; key = $Key; tally_url = $TallyUrl } | ConvertTo-Json | Set-Content -Encoding UTF8 -Path (Join-Path $Dest 'config.json')
# The key stays readable by administrators and the system only
icacls $Dest /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null

try { Invoke-WebRequest -Uri $TallyUrl -UseBasicParsing -TimeoutSec 8 | Out-Null; Write-Host "Tally answered at $TallyUrl." -ForegroundColor Green }
catch { Write-Host "Tally did not answer at $TallyUrl. Open Tally, then F1 Help > Settings > Connectivity: 'acts as' Both (or Server), port 9000." -ForegroundColor Yellow }

$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + (Join-Path $Dest 'connector.ps1') + '"')
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
$taskPrincipal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $taskPrincipal | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "Installed and running. Check Connect > Tally in My Accountant: this connector should show Online within a minute." -ForegroundColor Green
Write-Host "Log file: $Dest\connector.log"
