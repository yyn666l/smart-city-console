param(
    [ValidateRange(1,65535)][int]$WebPort = 4173,
    [string]$PublishCidr,
    [switch]$OpenBrowser
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$data = Join-Path $root 'data'
$pythonFamily = Join-Path $root '.venv/Scripts/python.exe'
if (-not $env:URBAN_FFMPEG -and -not (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue)) {
    throw '找不到 FFmpeg。请安装 FFmpeg 并将 ffmpeg.exe 所在目录加入 PATH。'
}
$webReady = $false
if (Test-Path -LiteralPath $pythonFamily) {
    & $pythonFamily -c 'import fastapi, uvicorn, sqlalchemy, cryptography, PIL' 2>$null
    $webReady = $LASTEXITCODE -eq 0
}
if (-not $webReady) {
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'setup.ps1')
    if ($LASTEXITCODE -ne 0) { throw '网站依赖安装失败。首次启动需要 Python 3.13。' }
}

$apiPort = if ($env:URBAN_MEDIAMTX_API_PORT) { [int]$env:URBAN_MEDIAMTX_API_PORT } else { 9997 }
if ($apiPort -lt 1 -or $apiPort -gt 65535) { throw 'MediaMTX 控制端口无效。' }
$api = "http://127.0.0.1:$apiPort/v3/paths/list"
$site = "http://127.0.0.1:$WebPort"
$media = $null

function Wait-Endpoint($url, $seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    do {
        try { return Invoke-RestMethod -Uri $url -TimeoutSec 2 } catch {}
        Start-Sleep -Milliseconds 250
    } while ((Get-Date) -lt $deadline)
    return $null
}

try {
    $receiver = Wait-Endpoint $api 1
    if (-not $receiver) {
        $exe = Join-Path $root 'runtime/mediamtx/windows_amd64/mediamtx.exe'
        if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw '找不到 MediaMTX，请使用包含 MediaMTX 的一体部署包。' }
        New-Item -ItemType Directory -Path $data -Force | Out-Null
        $config = Join-Path $data 'mediamtx.yml'
        if (-not (Test-Path -LiteralPath $config)) {
            if (-not $PublishCidr) {
                $physical = @(Get-NetAdapter -Physical | Where-Object Status -eq 'Up' | Select-Object -ExpandProperty ifIndex)
                $routes = @(Get-NetIPConfiguration | Where-Object { $_.InterfaceIndex -in $physical -and $_.IPv4DefaultGateway })
                $addresses = @($routes | ForEach-Object { $_.IPv4Address } | Where-Object IPAddress)
                if ($addresses.Count -eq 1) {
                    $PublishCidr = "$($addresses[0].IPAddress)/$($addresses[0].PrefixLength)"
                } elseif ($addresses.Count -gt 1) {
                    throw '有多个联网网卡，请用 -PublishCidr 指定手机所在的 IPv4 网段。'
                } else {
                    $PublishCidr = '127.0.0.1/32'
                }
            }
            if ($PublishCidr -notmatch '^(\d{1,3}\.){3}\d{1,3}/\d{1,2}$' -or
                ([int]($PublishCidr.Split('/')[1])) -gt 32 -or
                @($PublishCidr.Split('/')[0].Split('.') | Where-Object {[int]$_ -gt 255}).Count) {
                throw '推流网段格式应为 IPv4 CIDR，例如 192.168.1.0/24。'
            }
            $template = [IO.File]::ReadAllText((Join-Path $root 'deploy/mediamtx.yml'))
            [IO.File]::WriteAllText($config, $template.Replace('__PUBLISH_CIDR__',$PublishCidr), [Text.UTF8Encoding]::new($false))
            Write-Host "允许推流的网段 $PublishCidr"
        }
        $stdout = Join-Path $data 'mediamtx.stdout.log'
        $stderr = Join-Path $data 'mediamtx.stderr.log'
        $media = Start-Process -FilePath $exe -ArgumentList ('"' + $config + '"') -WorkingDirectory $data -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
        $receiver = Wait-Endpoint $api 10
        $media.Refresh()
        if ($media.HasExited -or -not $receiver -or -not $receiver.PSObject.Properties['items']) {
            Get-Content -LiteralPath $stdout,$stderr -Tail 12
            throw 'MediaMTX 启动失败，请检查推流端口和配置。'
        }
    } elseif (-not $receiver.PSObject.Properties['items']) {
        throw '本机控制端口已被其他服务占用。'
    }

    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'start-background.ps1') -Port $WebPort
    if ($LASTEXITCODE -ne 0) { throw '网站启动脚本失败。' }
    $health = Wait-Endpoint "$site/api/health" 15
    if (-not $health.ok) { throw '网站未就绪，请查看 data/server.stderr.log。' }
} catch {
    if ($media -and -not $media.HasExited) { Stop-Process -InputObject $media }
    throw
}

Write-Host "网站和 MediaMTX 已就绪 $site"
if ($OpenBrowser) { Start-Process $site }
