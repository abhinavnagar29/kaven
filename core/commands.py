"""What to type, on Ubuntu and on Windows (ADR 035).

A small model mixes the two up or invents options, so the commands it needs are looked up, not remembered.
One line: what you want | bash | PowerShell. Searched with core/search.py, so his wording need not match.
"""
from __future__ import annotations

from functools import lru_cache

from core import fixes, system
from core.search import Index

TABLE = r"""
list files in a folder, show hidden files, sizes and dates | ls -la | Get-ChildItem -Force
which folder am I in, current directory, print working directory | pwd | Get-Location
change folder, go to a directory | cd FOLDER | Set-Location FOLDER
make a new folder, create directory | mkdir -p FOLDER | New-Item -ItemType Directory -Force FOLDER
create a new empty file | touch FILE | New-Item FILE
copy a file | cp -n FILE TARGET | Copy-Item FILE TARGET
copy a whole folder with everything in it | cp -rn FOLDER TARGET | Copy-Item -Recurse FOLDER TARGET
move or rename a file | mv -n OLD NEW | Move-Item OLD NEW
delete a file, move to trash, recycle bin | gio trash FILE | Remove-Item FILE
delete a folder permanently with everything in it | rm -rI FOLDER | Remove-Item -Recurse -Confirm FOLDER
show the contents of a text file, read, print, cat | cat FILE | Get-Content FILE
first lines of a file, head | head -n 20 FILE | Get-Content FILE -TotalCount 20
last lines of a file, tail, follow a log as it grows | tail -n 20 -f FILE | Get-Content FILE -Tail 20 -Wait
count lines and words in a file | wc -lw FILE | Get-Content FILE | Measure-Object -Line -Word
find a file by name, search for a file | find ~ -iname '*NAME*' 2>/dev/null | Get-ChildItem ~ -Recurse -Filter '*NAME*' -ErrorAction SilentlyContinue
search for text inside files, grep | grep -rin 'TEXT' FOLDER | Get-ChildItem FOLDER -Recurse -File | Select-String 'TEXT'
replace text in a file, edit from the command line, sed | sed -i.bak 's/OLD/NEW/g' FILE | (Get-Content FILE) -replace 'OLD','NEW' | Set-Content FILE
open a file, folder or web page with its normal program | xdg-open FILE | Start-Process FILE
edit a text file in the terminal, editor, notepad | nano FILE | notepad FILE
compare two files, difference, diff | diff -u A B | Compare-Object (Get-Content A) (Get-Content B)
biggest files and folders, what is using, eating or filling my disk space | du -ah FOLDER 2>/dev/null | sort -rh | head -20 | Get-ChildItem FOLDER -Recurse -File | Sort-Object Length -Descending | Select-Object -First 20 FullName,Length
free disk space on every drive | df -h | Get-PSDrive -PSProvider FileSystem
zip a folder, compress, make an archive | zip -r OUT.zip FOLDER | Compress-Archive FOLDER OUT.zip
unzip, extract an archive | unzip FILE.zip -d FOLDER | Expand-Archive FILE.zip FOLDER
extract a tar.gz file | tar -xzf FILE.tar.gz | tar -xzf FILE.tar.gz
make a script executable, permission to run | chmod +x FILE | Unblock-File FILE
who can read or change a file, permissions, owner | stat FILE | Get-Acl FILE | Format-List
change the owner of a file | sudo chown USER:USER FILE | icacls FILE /setowner USER
checksum of a file, sha256, verify a download | sha256sum FILE | Get-FileHash FILE
install a program, software, app, package | sudo apt install NAME | winget install NAME
search for a program to install | apt search NAME | winget search NAME
remove or uninstall a program | sudo apt remove NAME | winget uninstall NAME
update everything, upgrade all software | sudo apt update && sudo apt upgrade | winget upgrade --all
list installed programs | apt list --installed 2>/dev/null | winget list
where is a program installed, which version is used | command -v NAME | (Get-Command NAME).Source
running programs, processes, task manager, cpu and memory use | ps aux --sort=-%cpu | head -15 | Get-Process | Sort-Object CPU -Descending | Select-Object -First 15
stop a program that hangs, kill a process, end task | pkill NAME | Stop-Process -Name NAME
force stop a process by its number, pid | kill -9 PID | Stop-Process -Id PID -Force
which program uses a port, port already in use | ss -ltnp | grep :PORT | Get-NetTCPConnection -LocalPort PORT | Select-Object OwningProcess
free memory, how much ram | free -h | Get-CimInstance Win32_OperatingSystem | Select-Object FreePhysicalMemory,TotalVisibleMemorySize
processor, cpu model, cores | lscpu | Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores
graphics card, gpu, nvidia use and memory | nvidia-smi | nvidia-smi
which version of the system, about this computer, os version | cat /etc/os-release | Get-ComputerInfo OsName,OsVersion
how long has the computer been on, uptime | uptime -p | (Get-Date) - (Get-CimInstance Win32_OperatingSystem).LastBootUpTime
battery level | cat /sys/class/power_supply/BAT*/capacity | (Get-CimInstance Win32_Battery).EstimatedChargeRemaining
my ip address, network settings | ip -brief address | Get-NetIPAddress -AddressFamily IPv4
is the internet working, ping | ping -c 4 1.1.1.1 | Test-Connection 1.1.1.1 -Count 4
wifi networks nearby, signal | nmcli device wifi list | netsh wlan show networks
connect to a wifi network | nmcli --ask device wifi connect NAME | netsh wlan connect name=NAME
dns lookup, ip of a website | getent hosts NAME | Resolve-DnsName NAME
download a file from a link, wget, curl | curl -LO URL | Invoke-WebRequest URL -OutFile FILE
services, is a service running | systemctl status NAME | Get-Service NAME
start or restart a service | sudo systemctl restart NAME | Restart-Service NAME
start a program when the computer starts, autostart service | sudo systemctl enable NAME | Set-Service NAME -StartupType Automatic
system log, errors, event viewer | journalctl -p err -b --no-pager | tail -40 | Get-WinEvent -FilterHashtable @{LogName='System';Level=2} -MaxEvents 40
run something every day, schedule, cron, task scheduler | crontab -e | schtasks /create /tn NAME /tr PROGRAM /sc daily /st 09:00
environment variables, show path | printenv | Get-ChildItem Env:
set an environment variable for this terminal | export NAME=VALUE | $env:NAME = 'VALUE'
history of commands I typed | history | Get-History
help for a command, manual, options | man NAME | Get-Help NAME -Examples
run as administrator, root, sudo | sudo COMMAND | Start-Process powershell -Verb RunAs
who am I, user name | whoami | whoami
copy output to the clipboard | COMMAND | xclip -selection clipboard | COMMAND | Set-Clipboard
save output of a command to a file | COMMAND > FILE | COMMAND | Out-File -Encoding utf8 FILE
connect to another computer, remote, ssh | ssh USER@HOST | ssh USER@HOST
copy a file to another computer, scp | scp FILE USER@HOST:FOLDER | scp FILE USER@HOST:FOLDER
usb drives and disks, partitions | lsblk -f | Get-Disk
take a screenshot of the screen | import -window root ~/Pictures/screenshot.png | Start-Process ms-screenclip:
lock the screen | loginctl lock-session | rundll32.exe user32.dll,LockWorkStation
restart the computer, reboot | systemctl reboot | Restart-Computer
shut down the computer, power off | systemctl poweroff | Stop-Computer
make a python virtual environment and use it | python3 -m venv .venv && . .venv/bin/activate | py -m venv .venv; .venv\Scripts\Activate.ps1
convert a document to pdf, word to pdf | soffice --headless --convert-to pdf FILE | soffice --headless --convert-to pdf FILE
convert video or audio, mp4 to mp3, ffmpeg | ffmpeg -i IN.mp4 OUT.mp3 | ffmpeg -i IN.mp4 OUT.mp3
convert a picture, png to jpg | ffmpeg -i IN.png OUT.jpg | ffmpeg -i IN.png OUT.jpg
text of a pdf | pdftotext -layout FILE.pdf - | pdftotext -layout FILE.pdf -
firewall status | sudo ufw status | Get-NetFirewallProfile | Select-Object Name,Enabled
bluetooth devices | bluetoothctl devices | Get-PnpDevice -Class Bluetooth
""".strip()


@lru_cache
def _table() -> tuple[list[tuple[str, str, str]], Index]:
    rows = []
    for line in TABLE.splitlines():
        want, rest = line.split(" | ", 1)
        parts = rest.split(" | ")
        # commands contain pipes too: the PowerShell half starts where the first cmdlet or its own tool does
        cut = min(range(1, len(parts)), key=lambda i: _split_cost(parts, i))
        rows.append((want, " | ".join(parts[:cut]), " | ".join(parts[cut:])))
    return rows, Index(f"{want} {linux} {windows}" for want, linux, windows in rows)


_UNIX = {"sort", "head", "tail", "grep", "xclip"}


def _split_cost(parts: list[str], cut: int) -> int:
    first = [p.split()[0] for p in parts]
    return sum(w not in _UNIX for w in first[1:cut]) + 2 * (first[cut] in _UNIX)


def lookup(want: str, top: int = 4) -> list[tuple[str, str, str]]:
    rows, index = _table()
    found = index.search(want, top)
    return [rows[n] for n, score in found if score >= 0.4 * found[0][1]]


def how_to(want: str) -> str:
    """The commands for this computer, and steps if it is a known problem. The other system's commands are
    there too, so he can compare."""
    rows, here = lookup(want), system.current()
    steps = fixes.lookup(want, here.family)
    if steps or not rows:
        return steps or "nothing in the command list for that. Search the web for it"
    linux = here.family == "linux"
    return "\n".join(f"{w.split(',')[0]}:\n  here, {here.shell}: {a if linux else b}\n  on {'Windows, PowerShell' if linux else 'Linux, bash'}: {b if linux else a}"
                     for w, a, b in rows)
