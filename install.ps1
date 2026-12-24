# Install into a new user-owned checkout and launch a disposable MCP fixture.
param([Parameter(ValueFromRemainingArguments=$true)][string[]]$QuickstartArgs)
$ErrorActionPreference = 'Stop'
$ref = if ($env:CODING_MCP_REF) { $env:CODING_MCP_REF } else { 'master' }
if ($ref -notmatch '^[A-Za-z0-9._-]+$') { throw 'Invalid CODING_MCP_REF' }
$base = if ($env:CODING_MCP_INSTALL_ROOT) { $env:CODING_MCP_INSTALL_ROOT } else { Join-Path $env:LOCALAPPDATA 'coding-mcp' }
New-Item -ItemType Directory -Path $base -Force | Out-Null
$root = Join-Path $base ('install-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $root | Out-Null
$archive = Join-Path $root 'source.zip'
Invoke-WebRequest -UseBasicParsing -Uri "https://codeload.github.com/xiongnemo/coding-mcp/zip/$ref" -OutFile $archive
Expand-Archive -LiteralPath $archive -DestinationPath $root
Remove-Item -LiteralPath $archive
$dirs = @(Get-ChildItem -LiteralPath $root -Directory | Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'quickstart.py') })
if ($dirs.Count -ne 1) { throw 'Unexpected archive structure' }
$source = $dirs[0].FullName
$uv = Get-Command uv -ErrorAction SilentlyContinue | Select-Object -First 1
if ($uv) { $uvBin = $uv.Source } else {
    $uvDir = Join-Path $root 'uv'
    New-Item -ItemType Directory -Path $uvDir | Out-Null
    $installer = Join-Path $root 'install-uv.ps1'
    Invoke-WebRequest -UseBasicParsing -Uri 'https://astral.sh/uv/0.14.0/install.ps1' -OutFile $installer
    $oldUV = $env:UV_UNMANAGED_INSTALL
    try { $env:UV_UNMANAGED_INSTALL = $uvDir; & $installer }
    finally { $env:UV_UNMANAGED_INSTALL = $oldUV }
    $uvBin = Join-Path $uvDir 'uv.exe'
}
Push-Location -LiteralPath $source
try {
    Write-Host "Installed Coding MCP in $source"
    & $uvBin run --locked quickstart.py @QuickstartArgs
    exit $LASTEXITCODE
} finally { Pop-Location }
