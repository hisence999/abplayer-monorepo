# Opt-in helper: run in an Administrator PowerShell window ONLY if Windows Firewall is enabled
# and blocking Meta Quest 3 from reaching TCP port 8790 on the local network.
param(
    [int]$Port = 8790
)

$ruleName = "Spatial 3D Server (TCP $Port)"
$existing = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
if ($existing) {
    Write-Host "Firewall rule '$ruleName' already exists." -ForegroundColor Green
    exit 0
}

New-NetFirewallRule `
    -DisplayName $ruleName `
    -Direction Inbound `
    -Action Allow `
    -Protocol TCP `
    -LocalPort $Port `
    -Profile Private,Domain,Public | Out-Null

Write-Host "Added inbound Windows Firewall rule '$ruleName' for TCP port $Port." -ForegroundColor Green
