"""Read-only checks of this PC's Wi-Fi, network and health for the agent (ADR 016).

Every command is fixed here. The model only picks a name from CHECKS, so nothing it (or a web page it
read) writes ever reaches a command line. No check changes a setting or prints a Wi-Fi password.
"""
from __future__ import annotations

import subprocess
import sys

_PS = ["powershell", "-NoProfile", "-NonInteractive", "-Command"]

WINDOWS: dict[str, list[str]] = {
    "wifi": ["netsh", "wlan", "show", "interfaces"],
    "nearby_networks": ["netsh", "wlan", "show", "networks"],
    "saved_networks": ["netsh", "wlan", "show", "profiles"],
    "ip": ["ipconfig"],
    "internet": ["ping", "-n", "3", "1.1.1.1"],
    "lan_neighbors": ["arp", "-a"],
    "firewall": ["netsh", "advfirewall", "show", "allprofiles", "state"],
    "system": _PS + [
        "Get-CimInstance Win32_OperatingSystem | % { 'RAM free GB: {0:N1} of {1:N1}' -f ($_.FreePhysicalMemory/1MB), ($_.TotalVisibleMemorySize/1MB) }; "
        "Get-PSDrive -PSProvider FileSystem | ? Free | % { 'Disk {0}: {1:N1} GB free' -f $_.Name, ($_.Free/1GB) }; "
        "Get-CimInstance Win32_Battery | % { 'Battery: {0}%' -f $_.EstimatedChargeRemaining }"
    ],
}


LINUX: dict[str, list[str]] = {
    "wifi": ["nmcli", "-f", "ACTIVE,SSID,SIGNAL,RATE,SECURITY", "device", "wifi", "list", "--rescan", "no"],
    "nearby_networks": ["nmcli", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list"],
    "saved_networks": ["nmcli", "-f", "NAME,TYPE", "con", "show"],
    "ip": ["ip", "-brief", "address"],
    "internet": ["ping", "-c", "3", "-W", "2", "1.1.1.1"],
    "lan_neighbors": ["ip", "neighbour"],
    "firewall": ["grep", "-E", "^[A-Z]+=", "/etc/ufw/ufw.conf"],
    "system": ["sh", "-c", "free -h; df -h -x tmpfs -x devtmpfs -x squashfs -x efivarfs; "
                           "cat /sys/class/power_supply/BAT*/capacity 2>/dev/null | sed 's/^/Battery %: /'"],
}
CHECKS = LINUX if sys.platform == "linux" else WINDOWS


def check(name: str) -> str:
    command = CHECKS.get(name.strip().lower())
    if command is None:
        raise ValueError(f"unknown check '{name}': choose one of {', '.join(CHECKS)}")
    done = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=30,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    output = "\n".join(line.rstrip() for line in (done.stdout or done.stderr).splitlines() if line.strip())
    return output or f"the check returned nothing (exit code {done.returncode})"
