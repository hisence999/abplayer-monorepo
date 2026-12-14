param(
    [string]$UsbSerial = $env:ABPLAYER_QUEST_USB_SERIAL,
    [string]$FallbackIp = $env:ABPLAYER_QUEST_LAN_IP,
    [string]$QuestMac = $env:ABPLAYER_QUEST_MAC,
    [int]$Port = 5555,
    [int]$IntervalSeconds = 25,
    [switch]$Once
)

if (-not ($UsbSerial -or $FallbackIp -or $QuestMac)) {
    throw "Specify -UsbSerial, -FallbackIp or -QuestMac, or set ABPLAYER_QUEST_USB_SERIAL, ABPLAYER_QUEST_LAN_IP or ABPLAYER_QUEST_MAC."
}
$ErrorActionPreference = "SilentlyContinue"
$stateDir = Join-Path $env:LOCALAPPDATA "ABPlayerQuestAdb"
$identity = if ($UsbSerial) { $UsbSerial } elseif ($QuestMac) { $QuestMac } else { $FallbackIp }
$stateFile = Join-Path $stateDir ("last_ip_" + [Uri]::EscapeDataString($identity) + ".txt")
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null

function Get-SavedIp {
    if (Test-Path -LiteralPath $stateFile) {
        $ip = (Get-Content -LiteralPath $stateFile -Raw).Trim()
        if ($ip -match '^\d+\.\d+\.\d+\.\d+$') { return $ip }
    }
}

function Save-Ip([string]$ip) {
    if ($ip -match '^\d+\.\d+\.\d+\.\d+$') {
        Set-Content -LiteralPath $stateFile -Value $ip -NoNewline
    }
}

function Find-IpByMac([string]$mac) {
    if (-not $mac) { return $null }
    $norm = $mac.ToLower().Replace(":", "-")
    $line = arp -a | Select-String -SimpleMatch $norm | Select-Object -First 1
    if ($line -and $line.ToString() -match '(\d+\.\d+\.\d+\.\d+)') {
        return $Matches[1]
    }
    return $null
}

function Ensure-QuestConnected {
    Start-Process -FilePath "adb" -ArgumentList "start-server" -WindowStyle Hidden -Wait
    $devs = adb devices

    # 1. If USB Quest 3 is attached, read live wlan0 IP and make sure tcpip + wifi_sleep_policy=2 are active.
    if ($UsbSerial -and $devs -match "(?m)^$([regex]::Escape($UsbSerial))\s+device\b") {
        $wlan = adb -s $UsbSerial shell "ip -f inet addr show wlan0"
        $usbIp = $null
        if (($wlan -join "`n") -match 'inet (\d+\.\d+\.\d+\.\d+)/') { $usbIp = $Matches[1] }
        $policy = (adb -s $UsbSerial shell settings get global wifi_sleep_policy | Out-String).Trim()
        if ($policy -ne "2") {
            adb -s $UsbSerial shell settings put global wifi_sleep_policy 2 | Out-Null
        }
        if ($usbIp) {
            Save-Ip $usbIp
            $target = "${usbIp}:${Port}"
            if (-not ($devs -match "(?m)^$([regex]::Escape($target))\s+device\b")) {
                adb -s $UsbSerial tcpip $Port | Out-Null
                Start-Sleep -Seconds 1
                adb connect $target | Out-Null
            }
            return $target
        }
    }

    # 2. Try saved/fallback IP first, then MAC lookup from ARP if DHCP changed IP.
    $candidates = @()
    $saved = Get-SavedIp
    if ($saved) { $candidates += $saved }
    if ($FallbackIp -and $candidates -notcontains $FallbackIp) { $candidates += $FallbackIp }
    $macIp = Find-IpByMac $QuestMac
    if ($macIp -and ($candidates -notcontains $macIp)) { $candidates += $macIp }

    foreach ($ip in $candidates) {
        $target = "${ip}:${Port}"
        if ($devs -match "(?m)^$([regex]::Escape($target))\s+device\b") {
            $pong = adb -s $target shell "echo ok"
            if (($pong -join "") -match "ok") {
                Save-Ip $ip
                return $target
            }
            adb disconnect $target | Out-Null
        }
        $conn = adb connect $target
        if (($conn -join "`n") -match "connected to|already connected") {
            $pong = adb -s $target shell "echo ok"
            if (($pong -join "") -match "ok") {
                Save-Ip $ip
                return $target
            }
        }
    }
    return $null
}

while ($true) {
    $ts = Get-Date -Format "HH:mm:ss"
    $online = Ensure-QuestConnected
    if ($online) {
        Write-Output "[$ts] Quest 3 wireless ADB online: $online"
    } else {
        Write-Output "[$ts] Quest 3 wireless ADB offline (waiting for wake/USB...)"
    }
    if ($Once) { break }
    Start-Sleep -Seconds $IntervalSeconds
}
