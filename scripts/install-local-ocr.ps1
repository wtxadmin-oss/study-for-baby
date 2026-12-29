[CmdletBinding()]
param()
# Portable extraction only. Never execute the upstream installers, modify
# PATH/registry, install a service, or write into the application/database.
$ErrorActionPreference = 'Stop'
$root = 'E:\study-for-baby-tools\tesseract-5.5.3-verified'
$lock = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'local-ocr-lock.json') -Raw | ConvertFrom-Json
$runtime = Join-Path $root 'runtime'
if (Test-Path -LiteralPath $runtime -PathType Container) {
    & (Join-Path $PSScriptRoot 'verify-local-ocr.ps1')
    return
}
if (-not (Test-Path -LiteralPath $root)) {
    New-Item -ItemType Directory -Path $root | Out-Null
}
if ((Get-Item -LiteralPath $root -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
    throw 'OCR dependency directory cannot be a link or junction.'
}
function Assert-FileHash($path,$entry) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing checked file: $path" }
    $file = Get-Item -LiteralPath $path -Force
    if (($file.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $file.Length -ne $entry.size -or
        (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $entry.sha256) {
        throw "Digest mismatch: $path"
    }
}
function Receive-Verified($entry,$path) {
    if (-not (Test-Path -LiteralPath $path)) {
        $partial = $path + '.partial'
        if (Test-Path -LiteralPath $partial) { throw "A prior partial file exists: $partial" }
        & curl.exe --fail --location --silent --show-error --max-time 240 --output $partial $entry.url
        if ($LASTEXITCODE -ne 0) { throw 'Download failed; no unverified file will be used.' }
        Assert-FileHash $partial $entry
        Move-Item -LiteralPath $partial -Destination $path
    }
    Assert-FileHash $path $entry
}
foreach ($asset in $lock.archives) {
    Receive-Verified $asset (Join-Path $root $asset.path)
}
$extractor = Join-Path $root '7zip'
if (-not (Test-Path -LiteralPath $extractor)) {
    New-Item -ItemType Directory -Path $extractor | Out-Null
    & (Join-Path $root '7zr.exe') x (Join-Path $root '7z2606-x64.exe') "-o$extractor" 7z.exe 7z.dll License.txt -y
    if ($LASTEXITCODE -ne 0) { throw 'Verified 7-Zip extraction failed.' }
}
if ((Get-Item -LiteralPath $extractor -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
    throw 'Extractor cannot be a link or junction.'
}
foreach ($entry in $lock.extractor_files) { Assert-FileHash (Join-Path $extractor $entry.path) $entry }
if (@(Get-ChildItem -LiteralPath $extractor -Force).Count -ne $lock.extractor_files.Count) {
    throw 'Unexpected extractor files.'
}
New-Item -ItemType Directory -Path $runtime | Out-Null
& (Join-Path $extractor '7z.exe') x (Join-Path $root 'tesseract-ocr-w64-setup-5.5.3.20260724.exe') "-o$runtime" tesseract.exe '*.dll' 'doc\LICENSE' 'doc\AUTHORS' 'doc\README.md' '-x!$PLUGINSDIR\*' -y
if ($LASTEXITCODE -ne 0) { throw 'Verified Tesseract extraction failed.' }
$modelDir=Join-Path $runtime 'tessdata'
New-Item -ItemType Directory -Path $modelDir | Out-Null
Receive-Verified $lock.model (Join-Path $modelDir 'eng.traineddata')
& (Join-Path $PSScriptRoot 'verify-local-ocr.ps1')
