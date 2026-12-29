[CmdletBinding()]
param(
    [string]$PgRoot = 'E:\study-for-baby-postgres',
    [ValidateRange(1024,65535)][int]$ApiPort = 8000,
    [switch]$ShowEditorKey,
    [switch]$ShowReviewerKey,
    [switch]$UseTokenPlanPrototype,
    [switch]$UseLocalASR,
    [switch]$UseLocalClassroomASR,
    [switch]$UseLocalOCR
)
$ErrorActionPreference = 'Stop'
$backend = Join-Path $PSScriptRoot '..\backend'
$secure = Join-Path $PgRoot 'local-credentials'
$credentialFile = Join-Path $secure 'app.xml'
$editorFile = Join-Path $secure 'studio-editor.xml'
$reviewerFile=Join-Path $secure 'studio-reviewer.xml'
$python = Join-Path $backend '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $credentialFile -PathType Leaf)) {
    throw 'Missing DPAPI-protected PostgreSQL credential for this Windows account.'
}
if (-not (Test-Path -LiteralPath $editorFile -PathType Leaf)) {
    $key = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(24))
    [pscredential]::new('study-studio', (ConvertTo-SecureString $key -AsPlainText -Force)) |
        Export-Clixml -LiteralPath $editorFile
}
$editor = Import-Clixml -LiteralPath $editorFile
if (-not (Test-Path -LiteralPath $reviewerFile -PathType Leaf)) {
    $reviewKey=[Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(24))
    [pscredential]::new('study-reviewer',(ConvertTo-SecureString $reviewKey -AsPlainText -Force)) |
        Export-Clixml -LiteralPath $reviewerFile
}
$reviewer=Import-Clixml -LiteralPath $reviewerFile
if ($ShowReviewerKey) { $reviewer.GetNetworkCredential().Password; return }
if ($ShowEditorKey) {
    # This switch is intended for the owner in an interactive, private terminal.
    $editor.GetNetworkCredential().Password
    return
}
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Create backend/.venv and install backend/requirements.txt first.'
}
$dbReady = Join-Path $PgRoot 'pgsql\bin\pg_isready.exe'
& $dbReady -h 127.0.0.1 -p 15432 -d study_for_baby
if ($LASTEXITCODE -ne 0) { throw 'Start the E-drive PostgreSQL instance first.' }

$old = @{}
$variables = @{
    PGHOST = '127.0.0.1'
    PGPORT = '15432'
    PGDATABASE = 'study_for_baby'
    PGUSER = 'study_baby'
    PGPASSWORD = (Import-Clixml -LiteralPath $credentialFile).GetNetworkCredential().Password
    STUDY_EDITOR_KEY = $editor.GetNetworkCredential().Password
    STUDY_WEB_SEARCH_URL = $null
    STUDY_OPEN_LIBRARY_SEARCH = '1'
    STUDY_WEB_SEARCH_KEY = $null
    STUDY_QWEN_SEARCH_KEY = $null
    STUDY_VOLCENGINE_SPEECH_API_KEY = $null
    STUDY_TTS_STORAGE = 'E:\study-for-baby-knowledge\narration'
    STUDY_READING_STORAGE = 'E:\study-for-baby-knowledge\open-readers'
    STUDY_DRAFT_MODEL_URL = $null
    STUDY_DRAFT_MODEL_ID = $null
    STUDY_DRAFT_MODEL_KEY = $null
    STUDY_LOCAL_TOKEN_PLAN_PROTOTYPE = $null
    STUDY_LOCAL_CLASSROOM_ASR = $null
    STUDY_LOCAL_ASR_ENABLED = $null
    STUDY_LOCAL_ASR_EXECUTABLE = $null
    STUDY_LOCAL_ASR_EXECUTABLE_SHA256 = $null
    STUDY_LOCAL_ASR_MODEL = $null
    STUDY_LOCAL_ASR_MODEL_SHA256 = $null
    STUDY_LOCAL_READER_OCR = $null
    STUDY_LOCAL_OCR_EXECUTABLE = $null
    STUDY_LOCAL_OCR_EXECUTABLE_SHA256 = $null
    STUDY_LOCAL_OCR_MODEL = $null
    STUDY_LOCAL_OCR_MODEL_SHA256 = $null
    STUDY_LOCAL_OCR_LOCK = $null
    STUDY_LOCAL_OCR_LOCK_SHA256 = $null
    STUDY_REVIEWER_KEY = $reviewer.GetNetworkCredential().Password
    STUDY_REQUIRE_REVIEW = '1'
    STUDY_MEDIA_SPEECH_URL=$null
    STUDY_MEDIA_SPEECH_KEY=$null
    STUDY_MEDIA_VISION_URL=$null
    STUDY_MEDIA_VISION_KEY=$null
    STUDY_DIALOGUE_URL=$null
    STUDY_DIALOGUE_KEY=$null
    STUDY_DIALOGUE_MODEL=$null
    STUDY_DATABASE_URL = $null
    STUDY_KNOWLEDGE_STORAGE = 'E:\study-for-baby-knowledge\objects'
    STUDY_MATERIAL_STORAGE = 'E:\study-for-baby-knowledge\materials'
    STUDY_FAMILY_MEDIA_STORAGE = 'E:\study-for-baby-knowledge\family-media'
    PGOPTIONS = $null
    PGSERVICE = $null
}
# Use the verified personal E-drive tools only for this app process. Leave
# inherited PATH unchanged when either executable is absent.
$ffmpegBin='E:\study-for-baby-tools\ffmpeg-9.1-essentials\verified\ffmpeg-9.1-essentials_build\bin'
if ((Test-Path -LiteralPath (Join-Path $ffmpegBin 'ffmpeg.exe') -PathType Leaf) -and
    (Test-Path -LiteralPath (Join-Path $ffmpegBin 'ffprobe.exe') -PathType Leaf)) {
    $inheritedPath=[Environment]::GetEnvironmentVariable('PATH','Process')
    $variables.PATH=if ($inheritedPath) { $ffmpegBin + ';' + $inheritedPath } else { $ffmpegBin }
}
if ($UseLocalClassroomASR -and -not $UseLocalASR) { throw '-UseLocalClassroomASR also requires -UseLocalASR.' }
# The local ASR lane starts disabled. The installer creates only an E-drive
# dependency manifest; enable it for this loopback process deliberately.
if ($UseLocalASR) {
    $asrRoot='E:\study-for-baby-tools\whisper-1.8.6'
    $manifestPath=Join-Path $asrRoot 'manifest.json'
    if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) {
        throw 'Run scripts/install-local-asr.ps1 before using -UseLocalASR.'
    }
    $manifest=Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
    $exe=(Resolve-Path -LiteralPath $manifest.executable).Path
    $model=(Resolve-Path -LiteralPath $manifest.model).Path
    if (-not $exe.StartsWith($asrRoot+'\',[StringComparison]::OrdinalIgnoreCase) -or
        -not $model.StartsWith($asrRoot+'\',[StringComparison]::OrdinalIgnoreCase)) {
        throw 'Local ASR dependencies must remain inside the personal verified E-drive directory.'
    }
    if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant() -ne $manifest.executable_sha256 -or
        (Get-FileHash -LiteralPath $model -Algorithm SHA256).Hash.ToLowerInvariant() -ne $manifest.model_sha256) {
        throw 'Local ASR dependency hash mismatch.'
    }
    $variables.STUDY_LOCAL_ASR_ENABLED='1'
    if ($UseLocalClassroomASR) { $variables.STUDY_LOCAL_CLASSROOM_ASR='1' }
    $variables.STUDY_LOCAL_ASR_EXECUTABLE=$exe
    $variables.STUDY_LOCAL_ASR_EXECUTABLE_SHA256=$manifest.executable_sha256
    $variables.STUDY_LOCAL_ASR_MODEL=$model
    $variables.STUDY_LOCAL_ASR_MODEL_SHA256=$manifest.model_sha256
}
# Explicitly opt into the verified E-drive OCR runtime for this process.
if ($UseLocalOCR) {
    $ocr = & (Join-Path $PSScriptRoot 'verify-local-ocr.ps1')
    $variables.STUDY_LOCAL_READER_OCR = '1'
    $variables.STUDY_LOCAL_OCR_EXECUTABLE = $ocr.executable
    $variables.STUDY_LOCAL_OCR_EXECUTABLE_SHA256 = $ocr.executable_sha256
    $variables.STUDY_LOCAL_OCR_MODEL = $ocr.model
    $variables.STUDY_LOCAL_OCR_MODEL_SHA256 = $ocr.model_sha256
    $variables.STUDY_LOCAL_OCR_LOCK = $ocr.lock
    $variables.STUDY_LOCAL_OCR_LOCK_SHA256 = $ocr.lock_sha256
}
# Never inherit search/model credentials from unrelated environments.
$personalConfig='E:\study-for-baby-knowledge\personal-providers.xml'
if (Test-Path -LiteralPath $personalConfig -PathType Leaf) {
    $p=Import-Clixml -LiteralPath $personalConfig
    if ($p.WebUrl -and $p.WebKey) {
        $variables.STUDY_WEB_SEARCH_URL=$p.WebUrl
        $variables.STUDY_WEB_SEARCH_KEY=([pscredential]::new('search',$p.WebKey)).GetNetworkCredential().Password
    }
    if ($p.SpeechUrl -and $p.SpeechKey) {
        $variables.STUDY_MEDIA_SPEECH_URL=$p.SpeechUrl
        $variables.STUDY_MEDIA_SPEECH_KEY=([pscredential]::new('speech',$p.SpeechKey)).GetNetworkCredential().Password
    }
    if ($p.VisionUrl -and $p.VisionKey) {
        $variables.STUDY_MEDIA_VISION_URL=$p.VisionUrl
        $variables.STUDY_MEDIA_VISION_KEY=([pscredential]::new('vision',$p.VisionKey)).GetNetworkCredential().Password
    }
    if ($p.DialogueUrl -and $p.DialogueKey -and $p.DialogueModel) {
        $variables.STUDY_DIALOGUE_URL=$p.DialogueUrl
        $variables.STUDY_DIALOGUE_MODEL=$p.DialogueModel
        $variables.STUDY_DIALOGUE_KEY=([pscredential]::new('dialogue',$p.DialogueKey)).GetNetworkCredential().Password
    }
    if ($p.ModelUrl -and $p.ModelId -and $p.ModelKey) {
        $variables.STUDY_DRAFT_MODEL_URL=$p.ModelUrl
        $variables.STUDY_DRAFT_MODEL_ID=$p.ModelId
        $variables.STUDY_DRAFT_MODEL_KEY=([pscredential]::new('model',$p.ModelKey)).GetNetworkCredential().Password
    }
}
# Owner's explicitly selected local, loopback-only prototype. No ordinary
# pay-as-you-go fallback and no public deployment with a subscription key.
if ($UseTokenPlanPrototype) {
    $qwenKey=[Environment]::GetEnvironmentVariable('DASHSCOPE_TOKEN_PLAN_API_KEY','User')
    if (-not $qwenKey -or -not $qwenKey.StartsWith('sk-sp-')) {
        throw 'Personal Token Plan credential has not been configured.'
    }
    $variables.STUDY_QWEN_SEARCH_KEY=$null
    $variables.STUDY_DRAFT_MODEL_URL='https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions'
    $variables.STUDY_DRAFT_MODEL_ID='qwen3.7-plus'
    $variables.STUDY_DRAFT_MODEL_KEY=$qwenKey
    $variables.STUDY_LOCAL_TOKEN_PLAN_PROTOTYPE='1'
}
$qwenKey=$null
$variables.STUDY_VOLCENGINE_SPEECH_API_KEY=[Environment]::GetEnvironmentVariable('STUDY_VOLCENGINE_SPEECH_API_KEY','User')
foreach ($name in $variables.Keys) {
    $old[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
    if ($null -eq $variables[$name]) {
        # libpq distinguishes an absent service name from an empty service name.
        Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
    } else {
        [Environment]::SetEnvironmentVariable($name, $variables[$name], 'Process')
    }
}
Push-Location -LiteralPath $backend
try {
    & $python -m migrate
    if ($LASTEXITCODE -ne 0) { throw 'S04 schema setup failed.' }
    & $python -m uvicorn main:app --host 127.0.0.1 --port $ApiPort
    if ($LASTEXITCODE -ne 0) { throw 'FastAPI did not exit normally.' }
} finally {
    Pop-Location
    foreach ($name in $old.Keys) {
        if ($null -eq $old[$name]) {
            Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
        } else {
            [Environment]::SetEnvironmentVariable($name, $old[$name], 'Process')
        }
    }
}
