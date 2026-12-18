# Pasang Geoportal Downloader ke profil QGIS default.
#
#   powershell -ExecutionPolicy Bypass -File tools\pasang.ps1
#   powershell -ExecutionPolicy Bypass -File tools\pasang.ps1 -TanpaPasang   # uji + bikin zip saja
#
# Menjalankan seluruh uji, membangun dist\geoportal_downloader-<versi>.zip dari isi
# folder plugin, lalu memasangnya ke %APPDATA%\QGIS\QGIS3\profiles\default\python\plugins.
# Nomor versi dibaca dari metadata.txt, bukan ditulis di sini.

param(
    [switch]$TanpaPasang,
    [string]$ProfilPlugin = (Join-Path $env:APPDATA "QGIS\QGIS3\profiles\default\python\plugins\geoportal_downloader")
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$src = Join-Path (Split-Path $PSScriptRoot -Parent) "geoportal_downloader"
if (-not (Test-Path (Join-Path $src "metadata.txt"))) {
    throw "Folder plugin tidak ditemukan: $src"
}
Set-Location $src

$py = "C:\Program Files\QGIS 3.44.13\bin\python-qgis-ltr.bat"
if (-not (Test-Path $py)) { throw "Python QGIS tidak ditemukan: $py" }

$env:QT_QPA_PLATFORM = "offscreen"

foreach ($t in @(
    "test\uji_inti.py",
    "test\uji_harvest.py",
    "test\uji_auth.py",
    "test\smoke_simpul.py",
    "test\smoke_headless.py",
    "test\smoke_fase3.py",
    "test\smoke_fase4.py",
    "test\smoke_fase5.py",
    "test\smoke_fase6.py",
    "test\smoke_fase7.py"
)) {
    Write-Host "=== $t ===" -ForegroundColor Cyan
    & $py $t
    if ($LASTEXITCODE -ne 0) { throw "Gagal di $t" }
}

$versi = (Select-String -Path (Join-Path $src "metadata.txt") -Pattern '^\s*version\s*=\s*(\S+)').Matches[0].Groups[1].Value
if (-not $versi) { throw "Versi tidak terbaca dari metadata.txt" }
Write-Host "Versi plugin: $versi" -ForegroundColor Cyan

$distDir = Join-Path $src "dist"
$stage = Join-Path $distDir "geoportal_downloader"
$zipPath = Join-Path $distDir "geoportal_downloader-$versi.zip"

if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
New-Item -ItemType Directory -Path $stage -Force | Out-Null

Get-ChildItem -Force |
    Where-Object { $_.Name -notin @("dist", "__pycache__", ".git", "test", "logproses.md", "Makefile") -and $_.Extension -ne ".log" } |
    Copy-Item -Destination $stage -Recurse -Force
Get-ChildItem $stage -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
Get-ChildItem $stage -Recurse -File -Filter "*.pyc" | Remove-Item -Force

Compress-Archive -Path $stage -DestinationPath $zipPath -Force
Remove-Item $stage -Recurse -Force

if ($TanpaPasang) {
    Write-Host "SELESAI (tanpa pasang): $zipPath" -ForegroundColor Green
    return
}

if (Test-Path $ProfilPlugin) { Remove-Item $ProfilPlugin -Recurse -Force }
New-Item -ItemType Directory -Path (Split-Path $ProfilPlugin) -Force | Out-Null
Expand-Archive -Path $zipPath -DestinationPath (Split-Path $ProfilPlugin) -Force

Write-Host "SELESAI: $zipPath siap & terpasang di $ProfilPlugin" -ForegroundColor Green
