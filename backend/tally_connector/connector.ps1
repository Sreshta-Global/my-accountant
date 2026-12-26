# My Accountant - Tally connector
# Runs beside Tally (Tally.ERP 9 or any TallyPrime). Every few seconds it tells My Accountant whether
# Tally is reachable, collects the requests queued for it, sends each to Tally's own XML port and
# returns Tally's answer unchanged. It only makes outgoing HTTPS calls: no port is opened on this PC.
# Settings: config.json next to this file (written by install.ps1).

$ErrorActionPreference = 'Stop'
$Version = '1.3.0'
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Cfg = Get-Content -Raw -Path (Join-Path $Here 'config.json') | ConvertFrom-Json
$Server = $Cfg.server.TrimEnd('/')
$TallyUrl = if ($Cfg.tally_url) { $Cfg.tally_url } else { 'http://localhost:9000' }
$LogFile = Join-Path $Here 'connector.log'
# Read only unless writing was switched on at install (-AllowWrites): only Tally "Export" requests are passed on.
$AllowWrites = [bool]$Cfg.allow_writes

try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch {}

function Write-Log([string]$Message) {
    try {
        if ((Test-Path $LogFile) -and ((Get-Item $LogFile).Length -gt 5MB)) { Move-Item -Force $LogFile "$LogFile.old" }
        Add-Content -Path $LogFile -Value ("{0}  {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message)
    } catch {}
}

function Invoke-App([string]$Path, $Body) {
    $json = $Body | ConvertTo-Json -Depth 6 -Compress
    $bytes = [Text.Encoding]::UTF8.GetBytes($json)
    Invoke-RestMethod -Uri ($Server + $Path) -Method Post -Body $bytes -TimeoutSec 120 `
        -ContentType 'application/json; charset=utf-8' -Headers @{ Authorization = 'Bearer ' + $Cfg.key }
}

function Test-Tally {
    try {
        $r = Invoke-WebRequest -Uri $TallyUrl -UseBasicParsing -TimeoutSec 8
        $text = ($r.Content -replace '<[^>]+>', ' ').Trim()
        return @{ ok = $true; product = $text; error = $null }
    } catch {
        return @{ ok = $false; product = $null; error = $_.Exception.Message }
    }
}

function Test-Allowed([string]$Xml) {
    if ($AllowWrites) { return $true }
    $req = [regex]::Match($Xml, '<TALLYREQUEST>\s*([^<]*?)\s*</TALLYREQUEST>', 'IgnoreCase')
    if (-not $req.Success -or $req.Groups[1].Value -ne 'Export') { return $false }
    if ($Xml -match '(?i)IMPORTDATA|<TALLYREQUEST>\s*(Import|Execute)') { return $false }
    return $true
}

function Send-ToTally([string]$Xml) {
    $bytes = [Text.Encoding]::UTF8.GetBytes($Xml)
    $r = Invoke-WebRequest -Uri $TallyUrl -Method Post -Body $bytes -ContentType 'text/xml; charset=utf-8' -UseBasicParsing -TimeoutSec 900
    $ms = New-Object IO.MemoryStream
    $r.RawContentStream.Position = 0
    $r.RawContentStream.CopyTo($ms)
    return $ms.ToArray()
}

# One copy at a time: a second copy (e.g. one left running by an earlier install) exits here
$mutex = New-Object Threading.Mutex($false, 'Global\MyAccountantTallyConnector')
if (-not $mutex.WaitOne(0)) { Write-Log "Connector $Version not started: another copy is already running."; exit 0 }
Write-Log ("Connector $Version started. Server $Server, Tally $TallyUrl, " + $(if ($AllowWrites) { 'reading and writing' } else { 'read only' }))
$lastState = ''
while ($true) {
    $wait = 15
    try {
        $t = Test-Tally
        $state = if ($t.ok) { 'Tally reachable' } else { "Tally not reachable: $($t.error)" }
        if ($state -ne $lastState) { Write-Log $state; $lastState = $state }
        $hello = Invoke-App '/api/tally-agent/hello' @{ version = $Version; pid = $PID; writes = $AllowWrites; tally_url = $TallyUrl; tally_ok = $t.ok; tally_error = $t.error; product = $t.product; host = $env:COMPUTERNAME }
        if ($hello.poll_seconds) { $wait = [int]$hello.poll_seconds }
        if ($t.ok) {
            for ($i = 0; $i -lt 25; $i++) {
                $n = Invoke-App '/api/tally-agent/next' @{}
                if (-not $n.job) { break }
                $job = $n.job
                if (-not (Test-Allowed $job.xml)) {
                    Write-Log ("Job {0} ({1}) refused: only reading from Tally is allowed on this PC." -f $job.id, $job.kind)
                    try { Invoke-App ("/api/tally-agent/jobs/" + $job.id) @{ ok = $false; error = 'Refused by the connector: it is set to read from Tally only.' } | Out-Null } catch {}
                    continue
                }
                try {
                    $answer = Send-ToTally $job.xml
                    $res = Invoke-App ("/api/tally-agent/jobs/" + $job.id) @{ ok = $true; body_b64 = [Convert]::ToBase64String($answer) }
                    Write-Log ("Job {0} ({1}): {2}" -f $job.id, $job.kind, $res.status)
                } catch {
                    Write-Log ("Job {0} ({1}) failed: {2}" -f $job.id, $job.kind, $_.Exception.Message)
                    try { Invoke-App ("/api/tally-agent/jobs/" + $job.id) @{ ok = $false; error = $_.Exception.Message } | Out-Null } catch {}
                }
                $wait = 2
            }
        }
    } catch {
        Write-Log ("Could not reach My Accountant: " + $_.Exception.Message)
        $wait = 30
    }
    Start-Sleep -Seconds $wait
}
