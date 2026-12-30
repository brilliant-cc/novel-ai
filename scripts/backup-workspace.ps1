[CmdletBinding()]
param(
    [string]$SourceRoot,
    [string]$Destination
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$source = if ($SourceRoot) { (Resolve-Path -LiteralPath $SourceRoot).Path } else { $repoRoot }
$vault = Join-Path $source 'vault'
$data = Join-Path $source 'data'
$backupDir = if ($Destination) { [System.IO.Path]::GetFullPath($Destination) } else { Join-Path $source 'backups' }

New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$archive = Join-Path $backupDir "literary-ai-workspace-$stamp.zip"
$items = @($vault, $data) | Where-Object { Test-Path -LiteralPath $_ -PathType Container }
if ($items.Count -eq 0) {
    throw "没有找到 vault 或 data 目录：$source"
}

Compress-Archive -Path $items -DestinationPath $archive -CompressionLevel Optimal
$hash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash
$manifest = [ordered]@{
    created_at = (Get-Date).ToString('o')
    source_root = $source
    included = @($items | ForEach-Object { Split-Path -Leaf $_ })
    archive = $archive
    sha256 = $hash
    note = '未包含 .env、.env.server 或其他密钥文件；请单独安全保存服务器配置。'
}
$manifestPath = [System.IO.Path]::ChangeExtension($archive, '.json')
$manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $manifestPath -Encoding utf8

Write-Host "备份完成：$archive" -ForegroundColor Green
Write-Host "SHA256：$hash"
Write-Host "清单：$manifestPath"
Write-Host '注意：备份不包含 .env 或 .env.server；密钥请单独安全保存。'

