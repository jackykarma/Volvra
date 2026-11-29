# 将 .drawio 导出为 PNG（需已安装 draw.io Desktop）
# Usage: .\drawio-export-png.ps1 -DrawioPath diagram.drawio [-Output diagram.png] [-Scale 2]
param(
  [Parameter(Mandatory = $true)][string]$DrawioPath,
  [string]$Output = "",
  [int]$Scale = 2,
  [int]$Border = 20
)

$drawioCandidates = @(
  "$env:ProgramFiles\draw.io\draw.io.exe",
  "$env:LocalAppData\Programs\draw.io\draw.io.exe",
  "${env:ProgramFiles(x86)}\draw.io\draw.io.exe"
)

$drawio = $null
foreach ($c in $drawioCandidates) {
  if ($c -and (Test-Path -LiteralPath $c)) { $drawio = $c; break }
}
if (-not $drawio) {
  $cmd = Get-Command draw.io, drawio -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($cmd) { $drawio = $cmd.Source }
}

if (-not $drawio) {
  Write-Error @"
未找到 draw.io Desktop。请先安装：
  winget install JGraph.Draw
或从 https://github.com/jgraph/drawio-desktop/releases 安装。
安装后可在 diagrams.net 中手动 文件 → Export as → PNG。
"@
  exit 1
}

$inPath = (Resolve-Path -LiteralPath $DrawioPath).Path
if (-not $Output) {
  $Output = [System.IO.Path]::ChangeExtension($inPath, ".png")
} else {
  $Output = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
}

$argList = @(
  "--export",
  "--format", "png",
  "--scale", "$Scale",
  "--border", "$Border",
  "--output", $Output,
  $inPath
)

$proc = Start-Process -FilePath $drawio -ArgumentList $argList -Wait -PassThru -NoNewWindow
Start-Sleep -Seconds 1

if (-not (Test-Path -LiteralPath $Output)) {
  Write-Error "导出失败：未生成 $Output（exit $($proc.ExitCode)）"
  exit 2
}
$len = (Get-Item -LiteralPath $Output).Length
if ($len -lt 64) {
  Write-Error "导出失败：$Output 为空或过小 ($len bytes)"
  exit 3
}

Write-Output (@{ ok = $true; drawio = $drawio; png = $Output; bytes = $len; scale = $Scale } | ConvertTo-Json -Compress)