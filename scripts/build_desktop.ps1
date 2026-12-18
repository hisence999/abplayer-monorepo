[CmdletBinding()]
param([switch]$SkipExport, [switch]$SkipTests, [switch]$Release, [switch]$PicoTest)
$ErrorActionPreference = 'Stop'
if ($PicoTest -and $Release) { throw 'PICO test builds cannot be released' }
$name = if ($PicoTest) { 'ABPlayer-Desktop-PICO-Test.exe' } else { 'ABPlayer-Desktop.exe' }
$pin = [string]$env:ABPLAYER_RELEASE_CERT_SHA256 -replace '[:\s]', ''
$picoPin = [string]$env:ABPLAYER_PICO_CERT_SHA256 -replace '[:\s]', ''
if ($PicoTest -and $picoPin -notmatch '^[a-fA-F0-9]{64}$') {
    throw 'PICO test desktop requires ABPLAYER_PICO_CERT_SHA256 from the trusted development signer'
}
if (($Release -or $pin) -and $pin -notmatch '^[a-fA-F0-9]{64}$') {
    throw 'Release desktop requires ABPLAYER_RELEASE_CERT_SHA256'
}
$root = Split-Path -Parent $PSScriptRoot
$oldCgo = $env:CGO_ENABLED
$stage = Join-Path $root ("desktop/dist/.build-" + [guid]::NewGuid().ToString('N'))
Push-Location (Join-Path $root 'desktop')
try {
    if (-not $SkipExport) {
        py -3 -B "$PSScriptRoot/export_services.py" --pack-embed --verify-clean
        if ($LASTEXITCODE -ne 0) { throw "Service export failed ($LASTEXITCODE)" }
    }
    if (-not $SkipTests) {
        py -3 -B "$PSScriptRoot/verify_all.py" --desktop-only
        if ($LASTEXITCODE -ne 0) { throw "Desktop checks failed ($LASTEXITCODE)" }
    }
    $contract = Get-Content -LiteralPath "$root/contracts/schema_version.json" -Raw | ConvertFrom-Json
    $package = $contract.android_package
    if ($package -cne 'com.abplayer.vr' -or $contract.pairing_scheme -cne 'abplayer-dist' -or $contract.protocol_version -ne 2) { throw 'Invalid distribution identity' }
    $env:CGO_ENABLED = '0'
    New-Item -ItemType Directory -Path $stage | Out-Null
    $exe = Join-Path $stage $name
    $flags = "-H windowsgui -s -w -X github.com/egoist/mygo.production=1 -X ab-player-desktop/internal/config.DefaultAppID=$package -X ab-player-desktop/internal/config.PairingScheme=$($contract.pairing_scheme)"
    if ($pin) { $flags += " -X ab-player-desktop/internal/apk.ReleaseCertSHA256=$pin" }
    if ($PicoTest) { $flags += ' -X main.picoTestBuild=1' }
    if ($PicoTest) { $flags += " -X ab-player-desktop/internal/apk.PicoCertSHA256=$picoPin" }
    go build -trimpath -buildvcs=false -tags 'mygo_noinspector,embed_bundle' -ldflags $flags -o $exe .
    if ($LASTEXITCODE -ne 0) { throw "Go build failed ($LASTEXITCODE)" }
    # Always audit the actual executable, even when reusing existing embed inputs.
    py -3 -B "$PSScriptRoot/export_services.py" --verify-exe $exe
    if ($LASTEXITCODE -ne 0) { throw "Embedded bundle verification failed ($LASTEXITCODE)" }
    $target = Join-Path $root "desktop/dist/$name"
    [IO.File]::Move($exe, $target, $true)
    Get-FileHash -LiteralPath $target -Algorithm SHA256 | Format-List
} finally {
    $env:CGO_ENABLED = $oldCgo
    Pop-Location
    if (Test-Path -LiteralPath $stage -PathType Container) {
        Add-Type -AssemblyName Microsoft.VisualBasic
        [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($stage, 'OnlyErrorDialogs', 'SendToRecycleBin')
    }
}
