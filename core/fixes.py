"""Common computer problems, and how to work through them on each system (ADR 036).

A block is: what goes wrong, in several wordings; then "linux:" and "windows:" steps, cheapest check first.
Looked up by core/commands.how_to, so the model works from a plan instead of guessing.
"""
from __future__ import annotations

import re
from functools import lru_cache

from core.search import Index

DATA = """
wifi is not working, no internet connection, cannot connect to the network
linux: nmcli radio wifi (on?); nmcli device status; ping -c 3 1.1.1.1 (works but names do not? then DNS: resolvectl status); rfkill list; sudo systemctl restart NetworkManager; journalctl -u NetworkManager -b | tail -30
windows: netsh wlan show interfaces; Test-Connection 1.1.1.1 -Count 3; ipconfig /flushdns; ipconfig /release; ipconfig /renew; then Settings > System > Troubleshoot

disk is full, no space left on device, low storage
linux: df -h; du -xh ~ --max-depth=2 2>/dev/null | sort -rh | head -20; sudo apt clean; journalctl --disk-usage then sudo journalctl --vacuum-size=200M; snap list --all | grep disabled; docker system df; empty the trash: gio trash --empty
windows: Get-PSDrive C; cleanmgr; Get-ChildItem ~ -Recurse -File -ErrorAction SilentlyContinue | Sort-Object Length -Descending | Select-Object -First 20 FullName,Length; Dism /Online /Cleanup-Image /StartComponentCleanup (as administrator)

apt error, package manager is locked or broken, could not get lock, unmet dependencies, dpkg was interrupted
linux: is an update running? ps aux | grep -E 'apt|dpkg'; wait for it to end; sudo dpkg --configure -a; sudo apt --fix-broken install; sudo apt update
windows: not a Windows problem. For winget: winget source reset --force

no sound, audio does not work, speaker or headphones silent
linux: wpctl status (right output? the * marks it); wpctl set-mute @DEFAULT_AUDIO_SINK@ 0; wpctl set-default ID; systemctl --user restart pipewire wireplumber; speaker-test -c 2 -l 1
windows: Get-Service Audiosrv; Restart-Service Audiosrv (as administrator); check the output device in Settings > System > Sound

computer is slow, laptop hangs, high cpu or memory use, freezing
linux: ps aux --sort=-%cpu | head; ps aux --sort=-%mem | head; free -h (swap in use?); systemd-analyze blame | head; sensors or cat /sys/class/thermal/thermal_zone*/temp
windows: Get-Process | Sort-Object CPU -Descending | Select-Object -First 10; Get-Process | Sort-Object WS -Descending | Select-Object -First 10; Get-CimInstance Win32_StartupCommand

app does not open, wont open, not opening, program crashes when it starts, nothing happens when I click it
linux: start it in a terminal to see its error (its command is in the Exec line of its .desktop file); journalctl --user -b | tail -30; is it still running? pgrep -a NAME; reinstall: sudo apt reinstall NAME
windows: Get-WinEvent -FilterHashtable @{LogName='Application';Level=2} -MaxEvents 10; Get-Process NAME; winget repair NAME

port already in use, address already in use, EADDRINUSE, server does not start
linux: ss -ltnp | grep :PORT; kill PID; or start on another port
windows: Get-NetTCPConnection -LocalPort PORT | Select-Object OwningProcess; Stop-Process -Id PID

permission denied, access is denied, not allowed to open or run a file
linux: ls -l FILE; stat FILE; chmod +x FILE for a script; sudo chown $USER FILE if it became root's; on a Windows drive (ntfs) chmod has no effect
windows: Get-Acl FILE | Format-List; Unblock-File FILE; for scripts: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned

command not found, is not recognized as a command
linux: command -v NAME; is it installed? apt list --installed 2>/dev/null | grep NAME; apt search NAME; echo $PATH; open a new terminal after installing
windows: Get-Command NAME; $env:Path -split ';'; winget search NAME; open a new PowerShell after installing

python module not found, ModuleNotFoundError, pip install fails, externally managed environment
linux: which python3; python3 -m venv .venv && . .venv/bin/activate; pip install NAME (inside it; Ubuntu refuses pip outside one); python -c "import NAME"
windows: py -0; py -m venv .venv; .venv\\Scripts\\Activate.ps1; pip install NAME

npm or node error, module not found, build fails, wrong node version
linux: node -v; cat package.json (engines?); rm -rf node_modules && npm ci; npm cache verify; read the FIRST error, not the last
windows: node -v; Remove-Item -Recurse node_modules; npm ci; npm cache verify

git push rejected, merge conflict, authentication failed
linux: git status; git pull --rebase; solve the files marked UU, git add them, git rebase --continue; git remote -v; a password no longer works on GitHub, use a token or gh auth login
windows: git status; git pull --rebase; git remote -v; git credential-manager github login

nvidia graphics card not detected, gpu driver problem, cuda not available, nvidia-smi fails
linux: nvidia-smi; lspci | grep -i nvidia; ubuntu-drivers devices; sudo ubuntu-drivers install; mokutil --sb-state (secure boot blocks unsigned drivers); reboot
windows: nvidia-smi; Get-PnpDevice -Class Display; winget install Nvidia.GeForceExperience or the driver from nvidia.com

bluetooth device does not connect or pair, headphones not found
linux: rfkill list bluetooth; systemctl status bluetooth; bluetoothctl devices; bluetoothctl remove ADDRESS then pair again; sudo systemctl restart bluetooth
windows: Get-Service bthserv; Restart-Service bthserv (as administrator); remove the device in Settings > Bluetooth and pair again

docker permission denied, cannot connect to the docker daemon, container exits at once
linux: systemctl status docker; sudo usermod -aG docker $USER then log out and in; docker ps -a; docker logs NAME
windows: is Docker Desktop running? wsl --status; docker ps -a; docker logs NAME

usb drive not showing, cannot mount disk, drive is read only
linux: lsblk -f; sudo dmesg | tail -20; udisksctl mount -b /dev/sdX1; a Windows drive is read only while Windows is hibernated: turn off Fast Startup there
windows: Get-Disk; Get-Volume; Repair-Volume -DriveLetter X -Scan

wrong time, clock differs between windows and ubuntu, dual boot time problem
linux: timedatectl; sudo timedatectl set-ntp true; for dual boot: timedatectl set-local-rtc 0
windows: w32tm /query /status; w32tm /resync; for dual boot: reg add HKLM\\SYSTEM\\CurrentControlSet\\Control\\TimeZoneInformation /v RealTimeIsUniversal /t REG_DWORD /d 1 (as administrator)

printer or scanner does not work
linux: lpstat -p -d; systemctl status cups; open http://localhost:631; cancel -a
windows: Get-Printer; Restart-Service Spooler (as administrator)

forgot which program changed something, system broken after an update, undo an update
linux: grep ' install \\| upgrade ' /var/log/dpkg.log | tail -20; hold a package back: sudo apt-mark hold NAME; choose the older kernel in the boot menu under Advanced options
windows: Get-HotFix | Sort-Object InstalledOn -Descending | Select-Object -First 5; wusa /uninstall /kb:NUMBER; System Restore: rstrui

website does not load, dns problem, certificate error
linux: ping -c 2 1.1.1.1; getent hosts NAME; resolvectl flush-caches; curl -vI https://NAME; date (a wrong clock breaks certificates)
windows: Test-Connection 1.1.1.1; Resolve-DnsName NAME; ipconfig /flushdns; Get-Date
""".strip()


@lru_cache
def _table() -> tuple[list[tuple[str, str, str]], Index]:
    rows = []
    for block in DATA.split("\n\n"):
        problem, linux, windows = block.split("\n")
        rows.append((problem, linux.removeprefix("linux: "), windows.removeprefix("windows: ")))
    return rows, Index(p for p, _, _ in rows)


_TROUBLE = re.compile(r"n.?t\b|\b(not|no|error|fail\w*|broke\w*|slow|full|cannot|stop\w*|wont|crash\w*|denied|hang\w*|fr[eo]+z\w*|wrong|stuck|problem|issue|lock\w*|reject\w*|conflict|"
                      r"already in use|forgot|fix|debug|repair|silent|missing|lost|differs)\b", re.IGNORECASE)


def lookup(text: str, family: str) -> str | None:
    if not _TROUBLE.search(text):
        return None
    rows, index = _table()
    found = index.search(text, 1)
    if not found or found[0][1] < 4:  # one shared common word is not a match
        return None
    problem, linux, windows = rows[found[0][0]]
    steps = (linux if family == "linux" else windows).split("; ")
    return f"Problem: {problem.split(',')[0]}. Check in this order, reading each result before the next step:\n" + "\n".join(f"{n}. {s}" for n, s in enumerate(steps, 1))
