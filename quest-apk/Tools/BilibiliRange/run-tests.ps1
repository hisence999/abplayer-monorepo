# Offline JVM tests. Use the Android build's Gradle cache or supply -ClassPath.
param([string]$ClassPath)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (!$ClassPath) {
    $gradle = if ($env:GRADLE_USER_HOME) { $env:GRADLE_USER_HOME } else { Join-Path $HOME '.gradle' }
    $cache = Join-Path $gradle 'caches/modules-2/files-2.1'
    $jars = foreach ($module in @('com.squareup.okhttp3/okhttp/4.12.0', 'com.squareup.okio/okio-jvm/3.6.0', 'org.jetbrains.kotlin/kotlin-stdlib/1.9.10')) {
        $jar = Get-ChildItem -Path (Join-Path $cache "$module/*/*.jar") -File |
            Where-Object { $_.Name -notmatch '-(sources|javadoc)\.jar$' } | Select-Object -First 1
        if (!$jar) { throw "Missing $module in Gradle cache, specify -ClassPath." }
        $jar.FullName
    }
    $ClassPath = $jars -join [IO.Path]::PathSeparator
}
$tempRoot = if ($env:ABPLAYER_VERIFY_SCRATCH) { $env:ABPLAYER_VERIFY_SCRATCH } else { [IO.Path]::GetTempPath() }
$tempRoot = [IO.Path]::GetFullPath($tempRoot)
$out = Join-Path $tempRoot ('abplayer-bili-range-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $out | Out-Null
try {
    & javac -encoding UTF-8 -cp $ClassPath -d $out (Join-Path $root 'Assets/Plugins/Android/BilibiliRangeInterceptor.java') (Join-Path $PSScriptRoot 'BilibiliRangeTest.java')
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & java -cp "$out;$ClassPath" com.abplayer.xr.BilibiliRangeTest
    exit $LASTEXITCODE
} finally {
    $target = (Resolve-Path -LiteralPath $out).Path
    if ([IO.Path]::GetDirectoryName($target) -ne $tempRoot.TrimEnd('\','/')) { throw "Unexpected test directory $target" }
    Add-Type -AssemblyName Microsoft.VisualBasic
    [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($target, 'OnlyErrorDialogs', 'SendToRecycleBin', 'ThrowException')
}
