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
exit $LASTEXITCODE
