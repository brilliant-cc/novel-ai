[CmdletBinding()]
param(
    [switch]$SkipNodeCheck
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$previousPythonPath = $env:PYTHONPATH
$previousLocation = Get-Location

function Invoke-Check {
    param(
        [Parameter(Mandatory = $true)][string]$Label,
        [Parameter(Mandatory = $true)][scriptblock]$Command
    )

    Write-Host "`n==> $Label" -ForegroundColor Cyan
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw "$Label 失败，退出码：$LASTEXITCODE"
    }
    Write-Host "通过：$Label" -ForegroundColor Green
}

try {
    Set-Location -LiteralPath $repoRoot
    $env:PYTHONPATH = Join-Path $repoRoot 'src'

    Invoke-Check 'Python 单元与 HTTP 集成测试（HTTP 测试会自动复制示例 Vault 到临时目录）' {
        python -m unittest discover -s tests -v
    }

    if (-not $SkipNodeCheck) {
        if (Get-Command node -ErrorAction SilentlyContinue) {
            Invoke-Check '前端 JavaScript 语法检查' {
                node --check src/literary_ai/web/app.js
            }
        }
        else {
            throw '未找到 Node.js。请安装 Node.js，或使用 -SkipNodeCheck 跳过前端语法检查。'
        }
    }

    Invoke-Check 'Python 源码编译检查' {
        python -m compileall -q src
    }

    if (Get-Command git -ErrorAction SilentlyContinue) {
        Invoke-Check 'Git diff 空白错误检查' {
            git diff --check
        }
    }
    else {
        Write-Warning '未找到 Git，跳过 git diff --check。'
    }

    if (Get-Command docker -ErrorAction SilentlyContinue) {
        if (Test-Path -LiteralPath '.env.server') {
            Invoke-Check 'Docker Compose 配置检查' {
                docker compose -f compose.server.yml config --quiet
            }
        }
        else {
            Write-Warning '检测到 Docker，但未找到 .env.server；跳过 Compose 配置检查。可先复制 .env.server.example。'
        }
    }
    else {
        Write-Warning '未找到 Docker，跳过 Docker Compose 检查。'
    }

    Write-Host "`n验证全部通过。测试不会写入项目真实 Vault，也不会启动常驻服务。" -ForegroundColor Green
}
finally {
    if ($null -eq $previousPythonPath) {
        Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
    }
    else {
        $env:PYTHONPATH = $previousPythonPath
    }
    Set-Location -LiteralPath $previousLocation
}
