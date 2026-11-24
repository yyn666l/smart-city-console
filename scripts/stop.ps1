$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$metadataPath = Join-Path $projectRoot 'data/server-process.json'
if (-not (Test-Path -LiteralPath $metadataPath)) { Write-Host '没有本项目的后台进程记录'; exit 0 }
$metadata = Get-Content -LiteralPath $metadataPath -Raw | ConvertFrom-Json
if ($metadata.root -ne $projectRoot) { throw '进程记录不属于此项目' }
$process = Get-Process -Id $metadata.pid -ErrorAction SilentlyContinue
if ($process) {
    $recordedTime = if ($metadata.startTime -is [datetime]) {
        $metadata.startTime.ToUniversalTime()
    } else {
        [datetimeoffset]::Parse($metadata.startTime).UtcDateTime
    }
    if ([math]::Abs(($process.StartTime.ToUniversalTime() - $recordedTime).TotalSeconds) -gt 2) { throw '进程标识已被其他进程复用，未停止' }
    if ($process.ProcessName -notlike 'python*') { throw '目标进程不是本项目 Python 服务，未停止' }
    & taskkill.exe /PID $process.Id /T /F | Out-Null
    if ($LASTEXITCODE -ne 0) { throw '停止本项目进程树失败' }
}
Remove-Item -LiteralPath $metadataPath
Write-Host '本项目服务已停止'
