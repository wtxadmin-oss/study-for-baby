[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$root = 'E:\study-for-baby-tools\tesseract-5.5.3-verified'
$runtime = Join-Path $root 'runtime'
$lockPath = Join-Path $PSScriptRoot 'local-ocr-lock.json'
$lock = Get-Content -LiteralPath $lockPath -Raw | ConvertFrom-Json
if (-not (Test-Path -LiteralPath $runtime -PathType Container)) {
    throw 'Run scripts/install-local-ocr.ps1 first; the personal E-drive OCR runtime is missing.'
}
foreach ($folder in @($root,$runtime)) {
    $item = Get-Item -LiteralPath $folder -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'OCR paths cannot be links or junctions.' }
}
$actual = @(Get-ChildItem -LiteralPath $runtime -Recurse -Force)
if ($actual | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }) {
    throw 'OCR runtime contains a link or junction.'
}
$files = @($actual | Where-Object { -not $_.PSIsContainer })
if ($files.Count -ne $lock.runtime_files.Count) { throw 'Unexpected or missing OCR runtime files.' }
foreach ($entry in $lock.runtime_files) {
    if ($entry.path -notmatch '^[A-Za-z0-9_.+-]+(/[A-Za-z0-9_.+-]+)*$' -or $entry.path -match '(^|/)\.\.?(/|$)') {
        throw 'Unsafe OCR lock path.'
    }
    $path = Join-Path $runtime $entry.path
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing OCR file: $($entry.path)" }
    $file=Get-Item -LiteralPath $path
    if ($file.Length -ne $entry.size -or
        (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $entry.sha256) {
        throw "OCR runtime digest mismatch: $($entry.path)"
    }
}
$exe = $lock.runtime_files | Where-Object path -eq 'tesseract.exe'
$model = $lock.runtime_files | Where-Object path -eq 'tessdata/eng.traineddata'
[pscustomobject]@{
    executable = Join-Path $runtime $exe.path
    executable_sha256 = $exe.sha256
    model = Join-Path $runtime $model.path
    model_sha256 = $model.sha256
    lock = (Resolve-Path -LiteralPath $lockPath).Path
    lock_sha256 = (Get-FileHash -LiteralPath $lockPath -Algorithm SHA256).Hash.ToLowerInvariant()
    files = $files.Count
}
