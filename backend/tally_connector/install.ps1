# Installs the My Accountant Tally connector on this PC (run in PowerShell "as Administrator").
#   .\install.ps1 -Key mak_xxxxxxxx                       (Tally on this PC, port 9000)
#   .\install.ps1 -Key mak_xxxxxxxx -TallyUrl http://192.168.1.20:9000   (Tally on another office PC)
#   .\install.ps1 -AllowWrites       (run again later: keeps the key already installed and lets My Accountant post into Tally)
# It copies the connector to C:\ProgramData\MyAccountantTally and starts it now and at every start-up
# (a Windows scheduled task running in the background, restarted if it ever stops).
param(
    [string]$Key = '',
    [string]$TallyUrl = 'http://localhost:9000',
    [string]$Server = '__SERVER_URL__',
    # Off by default: the connector only passes on requests that read from Tally. Posting into Tally is a separate choice.
    [switch]$AllowWrites,
    # Block other PCs from Tally's XML port on this PC (Windows Firewall). Tally checks no company password on that port,
    # so a company loaded here could otherwise be read from any office PC. The connector on this PC is not affected.
    [switch]$LockPort
)
$ErrorActionPreference = 'Stop'
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Please run PowerShell as Administrator (right-click > Run as administrator) and try again.'
}
$Dest = Join-Path $env:ProgramData 'MyAccountantTally'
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
$CfgPath = Join-Path $Dest 'config.json'
if (-not $Key -and (Test-Path $CfgPath)) {
    try { $Key = (Get-Content -Raw -Path $CfgPath | ConvertFrom-Json).key; Write-Host 'Keeping the connector key already installed.' } catch {}
}
if (-not $Key) { throw 'No connector key given. Copy it from My Accountant (Connect > Tally) and run again with -Key.' }
New-Item -ItemType Directory -Force -Path $Dest | Out-Null
Copy-Item -Force -Path (Join-Path $PSScriptRoot 'connector.ps1') -Destination $Dest
@{ server = $Server; key = $Key; tally_url = $TallyUrl; allow_writes = [bool]$AllowWrites } | ConvertTo-Json | Set-Content -Encoding UTF8 -Path $CfgPath
# The key stays readable by administrators, the system and the low-privilege LOCAL SERVICE account the task runs as
icacls $Dest /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-19:(OI)(CI)M' | Out-Null

try { Invoke-WebRequest -Uri $TallyUrl -UseBasicParsing -TimeoutSec 8 | Out-Null; Write-Host "Tally answered at $TallyUrl." -ForegroundColor Green }
catch { Write-Host "Tally did not answer at $TallyUrl. Open Tally, then F1 Help > Settings > Connectivity: 'acts as' Both (or Server), port 9000." -ForegroundColor Yellow }

$RuleName = 'My Accountant: Tally XML port, this PC only'
Remove-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue
$port = ([uri]$TallyUrl).Port
if ($LockPort -and ([uri]$TallyUrl).Host -in @('localhost', '127.0.0.1')) {
    # Windows Firewall does not filter this PC's own (loopback) connections, so Tally stays reachable for the connector
    New-NetFirewallRule -DisplayName $RuleName -Direction Inbound -Protocol TCP -LocalPort $port -Action Block -Profile Any | Out-Null
    Write-Host "Tally's port $port is now closed to other PCs (Windows Firewall rule '$RuleName')." -ForegroundColor Green
}

$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + (Join-Path $Dest 'connector.ps1') + '"')
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
# LOCAL SERVICE: a built-in account with few rights; it only needs to reach Tally and the internet
$taskPrincipal = New-ScheduledTaskPrincipal -UserId 'NT AUTHORITY\LOCALSERVICE' -LogonType ServiceAccount
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $taskPrincipal | Out-Null
Start-ScheduledTask -TaskName $TaskName
if ($AllowWrites) { Write-Host 'Posting into Tally is ALLOWED: My Accountant can create vouchers you post from it.' -ForegroundColor Yellow }
else { Write-Host 'Read only: My Accountant can read from Tally but not post into it.' }
Write-Host "Installed and running. Check Connect > Tally in My Accountant: this connector should show Online within a minute." -ForegroundColor Green
Write-Host "Log file: $Dest\connector.log"
