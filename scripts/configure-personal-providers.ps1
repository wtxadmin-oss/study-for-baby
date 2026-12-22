[CmdletBinding()]
param(
  [string]$WebSearchUrl,
  [string]$DraftModelUrl,
  [string]$DraftModelId
)
$ErrorActionPreference='Stop'
$root='E:\study-for-baby-knowledge'
$path=Join-Path $root 'personal-providers.xml'
if (-not $WebSearchUrl -and -not $DraftModelUrl) { throw 'Provide a personal HTTPS search or model endpoint.' }
foreach ($value in @($WebSearchUrl,$DraftModelUrl)) {
  if ($value) {
    $uri=[Uri]$value
    if (-not $uri.IsAbsoluteUri -or $uri.Scheme -ne 'https' -or $uri.UserInfo -or $uri.Query) {
      throw 'Provider URL must be HTTPS without embedded credentials or query.'
    }
  }
}
$settings=if (Test-Path -LiteralPath $path) { Import-Clixml -LiteralPath $path } else { @{} }
if ($WebSearchUrl) {
  $settings.WebUrl=$WebSearchUrl
  $settings.WebKey=Read-Host 'Personal web search key' -AsSecureString
}
if ($DraftModelUrl) {
  if (-not $DraftModelId) { throw 'DraftModelId is required.' }
  $settings.ModelUrl=$DraftModelUrl
  $settings.ModelId=$DraftModelId
  $settings.ModelKey=Read-Host 'Personal drafting model key' -AsSecureString
}
New-Item -ItemType Directory -Path $root -Force | Out-Null
$settings | Export-Clixml -LiteralPath $path
Write-Output 'Saved personal provider settings using Windows DPAPI. Restart the local app to apply.'
