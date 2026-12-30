[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$sourceVault = Join-Path $repoRoot 'examples\demo-vault'
$targetVault = Join-Path $repoRoot 'vault'
$dataDir = Join-Path $repoRoot 'data'

if (-not (Test-Path -LiteralPath $sourceVault -PathType Container)) {
    throw "未找到示例 Vault：$sourceVault"
}

if (Test-Path -LiteralPath $targetVault) {
    if (-not (Test-Path -LiteralPath $targetVault -PathType Container)) {
        throw "目标路径已存在但不是目录：$targetVault"
    }
    $existingItems = @(Get-ChildItem -LiteralPath $targetVault -Force)
    if ($existingItems.Count -gt 0) {
        throw "vault 目录不是空目录，为避免覆盖任何作品已停止。请备份后手动处理：$targetVault"
    }
}
else {
    New-Item -ItemType Directory -Path $targetVault -Force | Out-Null
}

Get-ChildItem -LiteralPath $sourceVault -Force | Copy-Item -Destination $targetVault -Recurse
New-Item -ItemType Directory -Path $dataDir -Force | Out-Null

Write-Host 'Docker 示例作品已准备完成：雾港来信' -ForegroundColor Green
Write-Host "Vault：$targetVault"
Write-Host "运行数据：$dataDir"
Write-Host '该脚本只接受空 vault 目录，不会合并或覆盖已有内容。'
