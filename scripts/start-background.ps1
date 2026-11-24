param([ValidateRange(1,65535)][int]$Port = 4173)
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$dataDirectory = Join-Path $projectRoot 'data'
$pythonPath = Join-Path $projectRoot '.venv/Scripts/python.exe'
New-Item -ItemType Directory -Path $dataDirectory -Force | Out-Null
try {
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 2
    if ($health.ok -and $health.version -eq '3.2.0') { Write-Host "服务已运行：http://127.0.0.1:$Port"; exit 0 }
} catch {}
$listenAddress = '127.0.0.1'
$proxyArguments = @()
$locationLan = Join-Path $dataDirectory 'mobile-location-lan.txt'
if (Test-Path -LiteralPath $locationLan) {
    $env:URBAN_MOBILE_LOCATION_CIDR = (Get-Content -LiteralPath $locationLan -Raw).Trim()
    if ($env:URBAN_MOBILE_LOCATION_CIDR) {
        $listenAddress = '0.0.0.0'
        $proxyArguments = @('--no-proxy-headers')
    }
}
$arguments = @('-m','uvicorn','backend.main:app','--app-dir',('"' + $projectRoot + '"'),'--host',$listenAddress,'--port',$Port,'--log-level','warning') + $proxyArguments
$process = Start-Process -FilePath $pythonPath -ArgumentList $arguments -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $dataDirectory 'server.stdout.log') -RedirectStandardError (Join-Path $dataDirectory 'server.stderr.log') -PassThru
@{pid=$process.Id;startTime=$process.StartTime.ToUniversalTime().ToString('o');root=$projectRoot} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $dataDirectory 'server-process.json') -Encoding utf8
Write-Host "服务已启动：http://127.0.0.1:$Port"
