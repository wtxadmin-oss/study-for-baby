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
    STUDY_DATABASE_URL = $null
    PGOPTIONS = $null
    PGSERVICE = $null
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
