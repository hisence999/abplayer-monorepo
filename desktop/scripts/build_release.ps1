[CmdletBinding()]
param([switch]$SkipExport, [switch]$SkipTests)
$ErrorActionPreference = 'Stop'
& "$PSScriptRoot/../../scripts/build_desktop.ps1" @PSBoundParameters
if ($LASTEXITCODE -ne 0) { throw "Desktop build failed ($LASTEXITCODE)" }
