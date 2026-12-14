from __future__ import annotations

import os
import socket
import subprocess
from dataclasses import dataclass


@dataclass(slots=True)
class LanEndpoint:
    ip: str
    kind: str  # "lan", "tailscale", "tun"


def discover_ipv4_endpoints() -> list[LanEndpoint]:
    seen: set[str] = set()
    results: list[LanEndpoint] = []

    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, family=socket.AF_INET)
        raw_ips = [item[4][0] for item in infos]
    except OSError:
        raw_ips = []

    for ip in raw_ips:
        if not ip or ip in seen or ip.startswith("127.") or ip.startswith("169.254."):
            continue
        seen.add(ip)
        if ip.startswith("198.18."):
            kind = "tun"
        elif ip.startswith("100."):
            kind = "tailscale"
        else:
            kind = "lan"
        results.append(LanEndpoint(ip=ip, kind=kind))

    order = {"lan": 0, "tailscale": 1, "tun": 2}
    results.sort(key=lambda e: (order.get(e.kind, 9), e.ip))
    return results


def check_windows_firewall_hint(port: int) -> str:
    if os.name != "nt":
        return ""
    ps_cmd = (
        "$active = Get-NetFirewallProfile -ErrorAction SilentlyContinue | Where-Object { $_.Enabled -eq $true }; "
        "if (-not $active) { Write-Output 'FW_DISABLED'; exit 0 }; "
        f"$rule = Get-NetFirewallPortFilter -ErrorAction SilentlyContinue | Where-Object {{ $_.LocalPort -eq '{port}' }}; "
        "if ($rule) { Write-Output 'FW_RULE_PRESENT' } else { Write-Output 'FW_ACTIVE_NO_PORT_RULE' }"
    )
    try:
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
        token = (res.stdout or "").strip()
    except Exception:
        return ""

    if token == "FW_DISABLED":
        return f"Windows Firewall: disabled across profiles (TCP {port} open on LAN)."
    if token == "FW_RULE_PRESENT":
        return f"Windows Firewall: active, explicit port rule for TCP {port} found."
    if token == "FW_ACTIVE_NO_PORT_RULE":
        return (
            f"[WARN] Windows Firewall is ENABLED with no explicit TCP {port} rule! "
            f"If Quest 3 cannot connect, run in elevated PowerShell:\n"
            f"       New-NetFirewallRule -DisplayName 'Spatial 3D Server ({port})' "
            f"-Direction Inbound -Action Allow -Protocol TCP -LocalPort {port}"
        )
    return ""


def format_startup_banner(host: str, port: int) -> str:
    endpoints = discover_ipv4_endpoints()
    lines = [
        "=" * 72,
        f"  Spatial 3D Server listening on {host}:{port}",
        f"  PC Local Dashboard : http://127.0.0.1:{port}/",
    ]
    lan_eps = [e for e in endpoints if e.kind == "lan"]
    ts_eps = [e for e in endpoints if e.kind == "tailscale"]
    tun_eps = [e for e in endpoints if e.kind == "tun"]

    if lan_eps:
        for ep in lan_eps:
            lines.append(f"  Quest 3 LAN Origin : http://{ep.ip}:{port}   <-- enter this in Quest 3")
    else:
        lines.append("  [WARN] No standard LAN IPv4 (192.168.x.x / 10.x.x.x) detected!")

    for ep in ts_eps:
        lines.append(f"  Tailscale Origin   : http://{ep.ip}:{port}   (if Quest 3 uses Tailscale)")
    for ep in tun_eps:
        lines.append(f"  [Ignore TUN IP]    : {ep.ip} (Clash/Meta virtual adapter — NOT reachable from Quest)")

    fw_hint = check_windows_firewall_hint(port)
    if fw_hint:
        lines.append(f"  {fw_hint}")
    lines.append("=" * 72)
    return "\n".join(lines)


if __name__ == "__main__":
    h = os.getenv("SPATIAL_HOST", "0.0.0.0")
    p = int(os.getenv("SPATIAL_PORT", "8790"))
    print(format_startup_banner(h, p))
