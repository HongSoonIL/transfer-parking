# API 서버와 실시간 수집기를 로그인할 때 자동으로 켠다 (Windows 작업 스케줄러).
#
#   powershell -ExecutionPolicy Bypass -File server\scripts\autostart.ps1 install     # 등록하고 바로 시작
#   ... status | stop | start | uninstall
#
# 프로그램이 죽으면 10초 뒤 다시 켠다. 로그는 data/out/logs/ (커밋하지 않음).
# run-api, run-collector는 작업 스케줄러가 부르는 내부용이다.
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('install', 'uninstall', 'start', 'stop', 'status', 'run-api', 'run-collector')]
    [string]$Action
)

$ErrorActionPreference = 'Stop'
$Server = Split-Path -Parent $PSScriptRoot
$Repo = Split-Path -Parent $Server
$Python = Join-Path $Repo '.venv\Scripts\python.exe'
$LogDir = Join-Path $Repo 'data\out\logs'
$Port = 8000
$Tasks = [ordered]@{
    'TransferParking-API'       = 'run-api'
    'TransferParking-Collector' = 'run-collector'
}

function Invoke-Forever([string]$Name, [string]$PyArgs) {
    New-Item -ItemType Directory -Force $LogDir | Out-Null
    $log = Join-Path $LogDir "$Name.log"
    $env:PYTHONIOENCODING = 'utf-8'
    $env:PYTHONUNBUFFERED = '1'
    Set-Location $Server
    while ($true) {
        # 5MB를 넘으면 하나만 남기고 넘긴다 (다시 켤 때만 확인)
        if ((Test-Path $log) -and (Get-Item $log).Length -gt 5MB) { Move-Item -Force $log "$log.old" }
        # PowerShell 5.1은 stderr를 오류로 감싸므로 cmd로 로그에 붙인다. 따옴표가 바뀌지 않게 Start-Process로 넘긴다
        $p = Start-Process cmd.exe -ArgumentList "/d /s /c `"`"$Python`" $PyArgs >> `"$log`" 2>&1`"" `
            -NoNewWindow -Wait -PassThru
        $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] exit $($p.ExitCode), restart in 10s"
        [IO.File]::AppendAllText($log, "$line`r`n")
        Start-Sleep -Seconds 10
    }
}

function Stop-Tasks {
    # 작업만 멈추면 하위 python이 남으므로, 이 스크립트의 실행 프로세스를 하위까지 함께 끝낸다
    $runners = Get-CimInstance Win32_Process -Filter "Name = 'powershell.exe'" | Where-Object {
        $_.CommandLine -and $_.CommandLine.Contains($PSCommandPath) -and $_.CommandLine -match 'run-(api|collector)\s*$'
    }
    foreach ($r in $runners) { $null = taskkill.exe /PID $r.ProcessId /T /F }
    foreach ($name in $Tasks.Keys) {
        if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $name }
    }
}

function Show-Status {
    foreach ($name in $Tasks.Keys) {
        $t = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
        $state = if ($t) { $t.State } else { '등록 안 됨' }
        Write-Output "${name}: $state"
    }
    try {
        $null = Invoke-RestMethod "http://127.0.0.1:$Port/health" -TimeoutSec 3
        Write-Output "API: 응답함 (http://127.0.0.1:$Port)"
    } catch { Write-Output 'API: 응답 없음' }
    $log = Join-Path $LogDir 'collector.log'
    if (Test-Path $log) { Write-Output "수집기 마지막 로그: $(Get-Content $log -Tail 1 -Encoding UTF8)" }

    $ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
    if (Test-Path $ts) {
        $ip = & $ts ip -4
        if ($LASTEXITCODE -eq 0 -and $ip) { Write-Output "앱 서버 주소: http://${ip}:$Port" }
        else { Write-Output 'Tailscale: 로그인 또는 연결 필요' }
    } else { Write-Output 'Tailscale: 설치 안 됨' }
}

switch ($Action) {
    'run-api' { Invoke-Forever 'api' "-m uvicorn api.main:app --host 0.0.0.0 --port $Port" }
    'run-collector' { Invoke-Forever 'collector' '-m batch.collect_live --loop' }
    'install' {
        if (-not (Test-Path $Python)) { throw "$Python 이 없습니다." }
        $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -Priority 5
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
        Stop-Tasks
        foreach ($name in $Tasks.Keys) {
            $exec = New-ScheduledTaskAction -Execute 'powershell.exe' -WorkingDirectory $Server `
                -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PSCommandPath`" $($Tasks[$name])"
            $null = Register-ScheduledTask -TaskName $name -Action $exec -Trigger $trigger -Settings $settings `
                -Principal $principal -Force
            Start-ScheduledTask -TaskName $name
        }
        Start-Sleep -Seconds 5
        Show-Status
    }
    'status' { Show-Status }
    'start' { foreach ($name in $Tasks.Keys) { Start-ScheduledTask -TaskName $name }; Start-Sleep -Seconds 5; Show-Status }
    'stop' { Stop-Tasks; Start-Sleep -Seconds 2; Show-Status }
    'uninstall' {
        Stop-Tasks
        foreach ($name in $Tasks.Keys) {
            if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
                Unregister-ScheduledTask -TaskName $name -Confirm:$false
            }
        }
        Show-Status
    }
}
