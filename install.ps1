param(
    [string]$ProjectDir = (Get-Location).Path,
    [string]$PersonaName = 'Assistant',
    [string]$Marker = '',
    [switch]$ApplySettings,
    [switch]$Force
)
$ErrorActionPreference = 'Stop'
$arguments = @((Join-Path $PSScriptRoot 'install.py'), '--dir', $ProjectDir)
if (-not $ApplySettings) { $arguments += '--no-settings' }
if ($Force) { $arguments += '--force' }
if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 @arguments
} else {
    & python @arguments
}
$exitCode = $LASTEXITCODE
if ($exitCode -eq 0 -and -not $ApplySettings) {
    Write-Host 'Hook configuration preview. Run install.ps1 with -ApplySettings to enable hooks.'
}
exit $exitCode
