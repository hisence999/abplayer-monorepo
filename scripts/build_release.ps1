# One signed, verified pair of artifacts for the same GitHub Release.
[CmdletBinding()]
param([ValidatePattern('^\d+\.\d+\.\d+$')][string]$VersionBase = '1.2.0', [switch]$LocalSigning)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $root 'desktop/dist'
if ($LocalSigning) { $env:ABPLAYER_RELEASE_CERT_SHA256 = & "$PSScriptRoot/local_signing.ps1" }
$pin = [string]$env:ABPLAYER_RELEASE_CERT_SHA256 -replace '[:\s]', ''
if ($pin -notmatch '^[a-fA-F0-9]{64}$') { throw 'Release requires ABPLAYER_RELEASE_CERT_SHA256' }
& "$PSScriptRoot/build_desktop.ps1" -Release
if ($LocalSigning) {
    & "$PSScriptRoot/local_signing.ps1" -SignApk -VersionBase $VersionBase
} else {
    & "$PSScriptRoot/build_apk.ps1" -Release -VersionBase $VersionBase
}
$settings = Get-Content -LiteralPath "$root/quest-apk/ProjectSettings/ProjectSettings.asset" -Raw
$code = [int][regex]::Match($settings, '(?m)^  AndroidBundleVersionCode: (\d+)').Groups[1].Value
if (!$code) { throw 'Missing Android versionCode' }
$apk = Join-Path $dist 'ABPlayer-Release.apk'
[IO.File]::Copy("$root/quest-apk/Build/ABPlayer-Release.apk", $apk, $true)
if ((Get-FileHash -LiteralPath $apk).Hash -ne (Get-FileHash -LiteralPath "$root/quest-apk/Build/ABPlayer-Release.apk").Hash) {
    throw 'Signed APK copy mismatch'
}
$previousTestApk = $env:ABPLAYER_TEST_SIGNED_APK
Push-Location "$root/desktop"
try {
    $env:ABPLAYER_TEST_SIGNED_APK = $apk
    go test -count=1 -run '^TestSignedReleaseAPK$' -ldflags "-X ab-player-desktop/internal/apk.ReleaseCertSHA256=$pin" ./internal/apk
    if ($LASTEXITCODE) { throw 'Desktop updater rejected the signed release APK' }
} finally {
    $env:ABPLAYER_TEST_SIGNED_APK = $previousTestApk
    Pop-Location
}
py -3 -B "$PSScriptRoot/release_manifest.py" --dist $dist --version "$VersionBase+$code" --code $code
if ($LASTEXITCODE -ne 0) { throw 'Release manifest generation failed' }
