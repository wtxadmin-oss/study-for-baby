# Verified, personal E-drive-only offline ASR dependencies. No system install,
# no API key, no automatic runtime start or project DB access.
$ErrorActionPreference='Stop'
$root='E:\study-for-baby-tools\whisper-1.8.6'
$zipSha='b07ea0b1b4115a38e1a7b07debf581f0b77d999925f8acb8f39d322b0ba0a822'
$modelSha='921e4cf8686fdd993dcd081a5da5b6c365bfde1162e72b08d75ac75289920b1f'
$zipUrl='https://github.com/ggml-org/whisper.cpp/releases/download/v1.8.6/whisper-bin-x64.zip'
$modelUrl='https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-tiny.en.bin'
New-Item -Path $root -ItemType Directory -Force | Out-Null
if ((Resolve-Path -LiteralPath $root).Path -ne $root) {throw 'Unexpected ASR storage root.'}
function Save-Verified($url,$target,$expected) {
    if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {
        $temp=$target+'.'+[Guid]::NewGuid().ToString('N')+'.partial'
        try {
            Invoke-WebRequest -Uri $url -OutFile $temp -UseBasicParsing
            if ((Get-FileHash -LiteralPath $temp -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) {
                throw 'Download digest mismatch.'
            }
            Move-Item -LiteralPath $temp -Destination $target
        } finally {
            if (Test-Path -LiteralPath $temp -PathType Leaf) {Remove-Item -LiteralPath $temp}
        }
    }
    if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) {
        throw "Verified asset mismatch: $target"
    }
}
$zip=Join-Path $root 'whisper-bin-x64.zip'
$model=Join-Path $root 'ggml-tiny.en.bin'
Save-Verified $zipUrl $zip $zipSha
Save-Verified $modelUrl $model $modelSha
$unpacked=Join-Path $root 'verified'
if (-not (Test-Path -LiteralPath $unpacked)) {
    # Archive is verified against the upstream GitHub release asset digest.
    Expand-Archive -LiteralPath $zip -DestinationPath $unpacked
}
$matches=@(Get-ChildItem -LiteralPath $unpacked -Recurse -File -Filter 'whisper-cli.exe')
if ($matches.Count -ne 1) {throw 'Expected exactly one whisper-cli.exe in the verified release.'}
$exe=$matches[0].FullName
# Verify every extracted file (including runtime DLLs) against the verified
# official archive. Refuse unexpected executable/DLL files.
Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive=[IO.Compression.ZipFile]::OpenRead($zip)
$expectedFiles=@{}
try {
    foreach($entry in $archive.Entries) {
        if (-not $entry.Name) {continue}
        $relative=$entry.FullName.Replace('/','\')
        $target=[IO.Path]::GetFullPath((Join-Path $unpacked $relative))
        if (-not $target.StartsWith($unpacked+'\',[StringComparison]::OrdinalIgnoreCase)) {throw 'Invalid archive path.'}
        if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {throw "Missing verified release file: $relative"}
        $stream=$entry.Open()
        try {
            $hash=[Security.Cryptography.SHA256]::Create()
            try {$expected=([BitConverter]::ToString($hash.ComputeHash($stream))).Replace('-','').ToLowerInvariant()} finally {$hash.Dispose()}
        } finally {$stream.Dispose()}
        if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) {throw "Extracted file mismatch: $relative"}
        $expectedFiles[$target]=$expected
    }
} finally {$archive.Dispose()}
foreach($file in (Get-ChildItem -LiteralPath $unpacked -Recurse -File)) {
    if ($file.Extension -in '.exe','.dll' -and -not $expectedFiles.ContainsKey($file.FullName)) {throw 'Unexpected executable in verified release directory.'}
}
$exeSha=$expectedFiles[$exe]
if (-not $exeSha) {throw 'Expected executable not present in archive.'}
@{executable=$exe;executable_sha256=$exeSha;model=$model;model_sha256=$modelSha;release='v1.8.6';archive_sha256=$zipSha} |
    ConvertTo-Json | Set-Content -LiteralPath (Join-Path $root 'manifest.json') -Encoding utf8
Write-Host 'Offline model ready. Start the private app with scripts/start-local.ps1 -UseLocalASR.'
