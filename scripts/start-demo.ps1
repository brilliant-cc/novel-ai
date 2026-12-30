[CmdletBinding()]
param(
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$demoRoot = Join-Path $env:TEMP ("literary-ai-demo-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))
$demoVault = Join-Path $demoRoot 'vault'
$dataDir = Join-Path $demoRoot 'data'

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw '找不到 Python。请先安装 Python 3.11+ 并确认 python 命令可用。'
}

New-Item -ItemType Directory -Path $demoVault -Force | Out-Null
Copy-Item -Path (Join-Path $repoRoot 'examples\demo-vault\*') -Destination $demoVault -Recurse -Force

# Use local model resolution and isolated demo storage, without changing model or auth variables.
$environmentNames = @(
    'LITERARY_AI_DEPLOYMENT_MODE',
    'LITERARY_AI_VAULT_DIR',
    'LITERARY_AI_DATA_DIR',
    'LITERARY_AI_SESSION_FILE',
    'LITERARY_AI_HOST',
    'LITERARY_AI_PORT'
)
$previousEnvironment = @{}
foreach ($name in $environmentNames) {
    $previousEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}

$serverProcess = $null
$url = $null
try {
    $env:LITERARY_AI_DEPLOYMENT_MODE = 'local'
    $env:LITERARY_AI_VAULT_DIR = $demoVault
    $env:LITERARY_AI_DATA_DIR = $dataDir
    $env:LITERARY_AI_SESSION_FILE = Join-Path $dataDir 'sessions.json'
    $env:LITERARY_AI_HOST = '127.0.0.1'

    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    try {
        $listener.Start()
        $port = ([System.Net.IPEndPoint]$listener.LocalEndpoint).Port
    }
    finally {
        $listener.Stop()
    }
    $env:LITERARY_AI_PORT = [string]$port

    $python = (Get-Command python).Source
    $serverProcess = Start-Process -FilePath $python -ArgumentList "-m literary_ai.cli --root . --host 127.0.0.1 --port $port" -WorkingDirectory $repoRoot -PassThru
    $url = "http://127.0.0.1:$port"
    $ready = $false
    $deadline = (Get-Date).AddSeconds(25)

    while ((Get-Date) -lt $deadline) {
        if (-not (Get-Process -Id $serverProcess.Id -ErrorAction SilentlyContinue)) {
            throw "示例服务提前退出。请检查启动窗口中的错误。临时示例目录：$demoRoot"
        }
        try {
            $response = Invoke-WebRequest -Uri "$url/auth/status" -UseBasicParsing -TimeoutSec 1
            if ($response.StatusCode -eq 200) {
                $ready = $true
                break
            }
        }
        catch {
            Start-Sleep -Milliseconds 300
        }
    }

    if (-not $ready) {
        Stop-Process -Id $serverProcess.Id -Force -ErrorAction SilentlyContinue
        throw "等待示例服务启动超时。临时示例目录：$demoRoot"
    }
}
finally {
    foreach ($name in $environmentNames) {
        $value = $previousEnvironment[$name]
        if ($null -eq $value) {
            Remove-Item "Env:$name" -ErrorAction SilentlyContinue
        }
        else {
            [Environment]::SetEnvironmentVariable($name, $value, 'Process')
        }
    }
}

Write-Host ''
Write-Host '示例模式已启动。' -ForegroundColor Green
Write-Host "网址：$url"
Write-Host '示例作品：雾港来信'
Write-Host "临时 Vault：$demoVault"
Write-Host '模型优先使用项目 .env，实际模型和来源见服务窗口的 Provider 行。'
Write-Host '本次只把 Vault、运行数据和会话文件写入临时目录；项目 .env 与真实 Vault 不会被修改。'
Write-Host '停止方式：在新打开的服务控制台按 Ctrl+C。'

if (-not $NoBrowser) {
    Start-Process $url
}
