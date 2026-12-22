[CmdletBinding()]
param(
    [string]$PgRoot = 'E:\study-for-baby-postgres',
    [ValidateRange(1024,65535)][int]$ApiPort = 8000,
    [switch]$ShowEditorKey
)
$ErrorActionPreference = 'Stop'
$backend = Join-Path $PSScriptRoot '..\backend'
$secure = Join-Path $PgRoot 'local-credentials'
$credentialFile = Join-Path $secure 'app.xml'
$editorFile = Join-Path $secure 'studio-editor.xml'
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
    STUDY_WEB_SEARCH_KEY = $null
    STUDY_DRAFT_MODEL_URL = $null
    STUDY_DRAFT_MODEL_ID = $null
    STUDY_DRAFT_MODEL_KEY = $null
    STUDY_DATABASE_URL = $null
    STUDY_KNOWLEDGE_STORAGE = 'E:\study-for-baby-knowledge\objects'
    PGOPTIONS = $null
    PGSERVICE = $null
}
# Never inherit search/model credentials from unrelated environments.
$personalConfig='E:\study-for-baby-knowledge\personal-providers.xml'
if (Test-Path -LiteralPath $personalConfig -PathType Leaf) {
    $p=Import-Clixml -LiteralPath $personalConfig
    if ($p.WebUrl -and $p.WebKey) {
        $variables.STUDY_WEB_SEARCH_URL=$p.WebUrl
        $variables.STUDY_WEB_SEARCH_KEY=([pscredential]::new('search',$p.WebKey)).GetNetworkCredential().Password
    }
    if ($p.ModelUrl -and $p.ModelId -and $p.ModelKey) {
        $variables.STUDY_DRAFT_MODEL_URL=$p.ModelUrl
        $variables.STUDY_DRAFT_MODEL_ID=$p.ModelId
        $variables.STUDY_DRAFT_MODEL_KEY=([pscredential]::new('model',$p.ModelKey)).GetNetworkCredential().Password
    }
}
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
