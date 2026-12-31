"""Everyday control of the computer (ADR 036): install and open apps, change settings, on Ubuntu and Windows.

The model says what it wants in words. Which package, which setting and which command that means is looked
up here, never made up by the model. Installing and changing settings wait for his click, which shows the
exact command. When Linux needs his password, the system's own window asks for it; TRAVO never sees it.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from core.search import Index

WINDOWS = os.name == "nt"
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9+._-]{0,80}$")

# what he may call it | Ubuntu package (apt: or snap:, + for snaps that need full access) | winget id
APPS = """
vlc, video player | apt:vlc | VideoLAN.VLC
chrome, google chrome | - | Google.Chrome
firefox | snap:firefox | Mozilla.Firefox
chromium | snap:chromium | Hibbiki.Chromium
vs code, vscode, visual studio code | snap:code+ | Microsoft.VisualStudioCode
sublime text | snap:sublime-text+ | SublimeHQ.SublimeText.4
pycharm | snap:pycharm-community+ | JetBrains.PyCharm.Community
intellij idea | snap:intellij-idea-community+ | JetBrains.IntelliJIDEA.Community
android studio | snap:android-studio+ | Google.AndroidStudio
spotify | snap:spotify | Spotify.Spotify
slack | snap:slack | SlackTechnologies.Slack
discord | snap:discord | Discord.Discord
telegram | snap:telegram-desktop | Telegram.TelegramDesktop
signal | snap:signal-desktop | OpenWhisperSystems.Signal
zoom | snap:zoom-client | Zoom.Zoom
teams, microsoft teams | snap:teams-for-linux | Microsoft.Teams
postman | snap:postman | Postman.Postman
obsidian, notes | snap:obsidian+ | Obsidian.Obsidian
gimp, photo editor | apt:gimp | GIMP.GIMP
inkscape, vector drawing | apt:inkscape | Inkscape.Inkscape
blender, 3d | apt:blender | BlenderFoundation.Blender
obs, obs studio, screen recorder | apt:obs-studio | OBSProject.OBSStudio
kdenlive, video editor | apt:kdenlive | KDE.Kdenlive
audacity, audio editor | apt:audacity | Audacity.Audacity
libreoffice, office | apt:libreoffice | TheDocumentFoundation.LibreOffice
thunderbird, email | snap:thunderbird | Mozilla.Thunderbird
qbittorrent, torrent | apt:qbittorrent | qBittorrent.qBittorrent
filezilla, ftp | apt:filezilla | -
wireshark, packet capture | apt:wireshark | WiresharkFoundation.Wireshark
flameshot, screenshot tool | apt:flameshot | Flameshot.Flameshot
steam, games | apt:steam-installer | Valve.Steam
gparted, partition editor | apt:gparted | -
git | apt:git | Git.Git
python, python3, pip | apt:python3-pip | Python.Python.3.12
node, nodejs, node js, npm | apt:nodejs | OpenJS.NodeJS.LTS
go, golang | apt:golang | GoLang.Go
java, jdk | apt:default-jdk | EclipseAdoptium.Temurin.21.JDK
c compiler, gcc, build tools | apt:build-essential | Microsoft.VisualStudio.2022.BuildTools
cmake | apt:cmake | Kitware.CMake
docker | apt:docker.io | Docker.DockerDesktop
ffmpeg | apt:ffmpeg | Gyan.FFmpeg
latex, texlive | apt:texlive | MiKTeX.MiKTeX
vim | apt:vim | vim.vim
neovim | apt:neovim | Neovim.Neovim
tmux | apt:tmux | -
htop, system monitor | apt:htop | -
curl | apt:curl | cURL.cURL
""".strip()


def _run(argv: list[str], timeout: float = 30) -> subprocess.CompletedProcess:
    return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=timeout,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _powershell(script: str) -> list[str]:
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]


@dataclass(frozen=True)
class Plan:
    description: str
    argv: list[str]
    check: Callable[[], str]  # says how things are now; run after the command
    timeout: float = 60

    def do(self) -> str:
        done = _run(self.argv, self.timeout)
        now = self.check()
        if done.returncode:
            why = (done.stderr or done.stdout).strip()[-600:]
            if done.returncode in (126, 127) and self.argv[0] == "pkexec":
                why = "the password window was closed, or no password was given"
            raise ValueError(f"it did not work: {why or f'exit code {done.returncode}'}\nNow: {now}")
        return f"done. Now: {now}"


# ---------- installing ----------

@lru_cache
def _apps() -> tuple[list[tuple[str, str, str]], dict[str, int]]:
    rows = [tuple(x.strip() for x in line.split("|")) for line in APPS.splitlines()]
    return rows, {name.strip(): n for n, row in enumerate(rows) for name in row[0].split(",")}


def _wanted(name: str) -> str:
    name = re.sub(r"\b(please|install|the|app|application|software|program|latest|version|of|on|my|computer|laptop|for|me)\b", " ", name.lower())
    return " ".join(name.split()).strip(" .\"'")


def _known(name: str) -> tuple[str, str, str] | None:
    rows, names = _apps()
    if name in names:
        return rows[names[name]]
    close = Index(names).closest(name.replace(" ", "")) if len(name) > 3 else []  # "spotfy"
    return rows[names[close[0]]] if close and close[0] in names else None


def _installed_linux(source: str, package: str) -> str:
    if source == "snap":
        done = _run(["snap", "list", package])
        return done.stdout.splitlines()[1].split()[1] if done.returncode == 0 and len(done.stdout.splitlines()) > 1 else ""
    done = _run(["dpkg-query", "-W", "-f", "${db:Status-Status} ${Version}", package])
    return done.stdout.split()[1] if done.returncode == 0 and done.stdout.startswith("installed ") else ""


def _install_linux(source: str, package: str, full_access: bool = False) -> Plan | str:
    if version := _installed_linux("apt", package) or _installed_linux("snap", package):
        return f"{package} is already installed (version {version}). Use open_app to start it."
    if source == "apt":
        candidate = re.search(r"Candidate: (?!\(none\))(\S+)", _run(["apt-cache", "policy", package]).stdout)
        if not candidate:
            raise ValueError(f"Ubuntu's software sources have no package called {package}")
        argv = ["pkexec", "apt-get", "install", "-y", package]
        about = f"from Ubuntu's own software sources, version {candidate[1]}"
    else:
        info = _run(["snap", "info", package], 60).stdout
        if not (publisher := re.search(r"^publisher:\s*(.+)$", info, re.M)):
            raise ValueError(f"the Snap Store has no {package}")
        full_access = full_access or bool(re.search(r"latest/stable:.*classic", info))
        argv = ["snap", "install", package, *(["--classic"] if full_access else [])]
        marked = publisher[1].strip()
        about = f"from the Snap Store, published by {marked.replace('*', '')}" + (
            " (a verified company)" if "**" in marked else " (a known community publisher)" if "*" in marked else " (NOT verified: anyone could have made this)")
        about += ". It gets full access to your files" if full_access else ""
    return Plan(f"Install {package}, {about}.\nCommand: {' '.join(argv)}\nYour system may ask for your password in its own window.", argv,
                lambda: f"{package} {v} is installed" if (v := _installed_linux(source, package)) else f"{package} is not installed", 1800)


def plan_install(asked: str) -> Plan | str:
    """A plan to show him, or an answer when there is nothing to do yet (installed already, or several choices)."""
    if match := re.fullmatch(r"\s*(apt|snap|winget):(\S+?)(\+?)\s*", asked):
        source, package, full = match.groups()
        if not NAME.match(package):
            raise ValueError("that is not a package name")
        return _install_windows(package) if source == "winget" else _install_linux(source, package, bool(full))
    if re.match(r"\s*(apt|snap|winget):", asked):
        raise ValueError("that is not a package name")
    name = _wanted(asked)
    if not name:
        raise ValueError("say which app to install")
    known = _known(name)
    if WINDOWS:
        if known and known[2] != "-":
            return _install_windows(known[2])
        found = _run(["winget", "search", name, "--accept-source-agreements"], 90).stdout.strip()
        return f"Not in my list. winget found:\n{found[:1500]}\nRun install_app again with winget:ID" if found else f"nothing found for {name}"
    if known and known[1] != "-":
        source, package = known[1].split(":")
        return _install_linux(source, package.rstrip("+"), package.endswith("+"))
    if known and known[0].startswith("chrome"):
        return ("Google does not put Chrome in Ubuntu's sources or the Snap Store. Install chromium instead (nearly the same browser), "
                "or he downloads the .deb from google.com/chrome and runs: sudo apt install ./google-chrome-stable_current_amd64.deb")
    package = name.replace(" ", "-")
    if NAME.match(package) and re.search(r"Candidate: (?!\(none\))", _run(["apt-cache", "policy", package]).stdout):
        return _install_linux("apt", package)
    lines = [f"apt:{x}" for x in _run(["apt-cache", "search", "--names-only", *name.split()]).stdout.splitlines()[:6]]
    if shutil.which("snap"):
        lines += [f"snap:{' '.join(x.split())[:110]}" for x in _run(["snap", "find", name], 60).stdout.splitlines()[1:6]]
    return ("Not in my list. These have a similar name. Pick the right one and run install_app again with its first word, like apt:NAME or snap:NAME:\n"
            + "\n".join(lines)) if lines else f"no package found for '{name}'. Search the web for how to install it on Ubuntu 24.04."


def _install_windows(package: str) -> Plan:
    argv = ["winget", "install", "--id", package, "-e", "--accept-source-agreements", "--accept-package-agreements"]
    return Plan(f"Install {package} with winget, accepting its licence.\nCommand: {' '.join(argv)}", argv,
                lambda: "installed" if package.lower() in _run(["winget", "list", "--id", package, "-e"], 90).stdout.lower() else "not installed", 1800)


# ---------- opening apps ----------

def _desktop_files() -> dict[str, str]:
    """Name shown in the menu -> id to launch it with."""
    found = {}
    places = [Path.home() / ".local/share/applications", Path("/usr/share/applications"), Path("/var/lib/snapd/desktop/applications"),
              Path("/var/lib/flatpak/exports/share/applications")]
    for path in (p for place in places if place.is_dir() for p in place.glob("*.desktop")):
        entry = path.read_text(encoding="utf-8", errors="replace").split("\n[Desktop Action")[0]
        fields = dict(re.findall(r"^(Name|GenericName|NoDisplay|Hidden|Keywords)=(.*)$", entry, re.M))
        if fields.get("NoDisplay") != "true" and fields.get("Hidden") != "true" and "Name" in fields:
            found.setdefault(f"{fields['Name']} ({fields.get('GenericName', '')} {path.stem})", path.stem)
    return found


def _start_menu() -> dict[str, str]:
    lines = _run(_powershell('Get-StartApps | ForEach-Object { "$($_.Name)`t$($_.AppID)" }'), 60).stdout.splitlines()
    return dict(line.split("\t", 1) for line in lines if "\t" in line)


def open_app(asked: str) -> str:
    apps, name = _start_menu() if WINDOWS else _desktop_files(), _wanted(re.sub(r"\b(open|start|launch|run)\b", " ", asked.lower()))
    names = list(apps)
    exact = [n for n, a in enumerate(names) if names[n].split(" (")[0].lower() == name]
    hits = exact or [n for n, _ in Index(names).search(name, 5)]
    if not hits:
        raise ValueError(f"no installed app matches '{asked}'. install_app can install it")
    chosen = names[hits[0]]
    argv = ["explorer.exe", f"shell:AppsFolder\\{apps[chosen]}"] if WINDOWS else ["gtk-launch", apps[chosen]]
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=not WINDOWS)
    return f"opened {chosen.split(' (')[0]}"


# ---------- settings ----------

@dataclass(frozen=True)
class Setting:
    words: str
    values: str  # on/off, a range like 0-100, or text
    read: Callable[[], str]
    write: Callable[[str], list[str]]


def _gsettings(schema: str, key: str, on: str = "true", off: str = "false") -> tuple[Callable[[], str], Callable[[str], list[str]]]:
    def read() -> str:
        value = _run(["gsettings", "get", schema, key]).stdout.strip()
        return "on" if value == on else "off" if value == off else value
    return read, lambda v: ["gsettings", "set", schema, key, {"on": on, "off": off}.get(v, v)]


def _out(*argv: str, pattern: str = r"(.*)", scale: float | None = None) -> Callable[[], str]:
    def read() -> str:
        match = re.search(pattern, _run(list(argv)).stdout)
        return "unknown" if not match else str(round(float(match[1]) * scale)) if scale else match[1].strip()
    return read


def _registry(path: str, name: str, on: int, off: int) -> tuple[Callable[[], str], Callable[[str], list[str]]]:
    def read() -> str:
        value = _run(_powershell(f"(Get-ItemProperty '{path}').{name}")).stdout.strip()
        return "on" if value == str(on) else "off"
    return read, lambda v: _powershell(f"Set-ItemProperty '{path}' -Name {name} -Value {on if v == 'on' else off}")


_POWER = ("gdbus", "call", "--session", "--dest", "org.gnome.SettingsDaemon.Power", "--object-path", "/org/gnome/SettingsDaemon/Power", "--method")
_THEME = "HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize"


def _wallpaper(value: str) -> list[str]:
    path = Path(value).expanduser().resolve()
    if not path.is_file() or path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        raise ValueError(f"{value} is not a picture I can find. Use find_file first, then give the full path")
    if WINDOWS:
        quoted = str(path).replace("'", "''")
        return _powershell("Add-Type -Name W -Namespace T -MemberDefinition '[DllImport(\"user32.dll\",CharSet=CharSet.Unicode)] public static extern int "
                           f"SystemParametersInfo(int a,int b,string c,int d);'; [T.W]::SystemParametersInfo(20,0,'{quoted}',3)")
    script = 'gsettings set org.gnome.desktop.background picture-uri "$1" && gsettings set org.gnome.desktop.background picture-uri-dark "$1"'
    return ["sh", "-c", script, "sh", path.as_uri()]


def _settings() -> dict[str, Setting]:
    if WINDOWS:
        return {
            "dark mode": Setting("dark mode theme night black light mode", "on/off", *_registry(_THEME, "AppsUseLightTheme", 0, 1)),
            "brightness": Setting("brightness screen brighter dimmer", "0-100",
                                  _out(*_powershell("(Get-CimInstance -Namespace root/WMI WmiMonitorBrightness).CurrentBrightness")),
                                  lambda v: _powershell(f"Invoke-CimMethod -InputObject (Get-CimInstance -Namespace root/WMI WmiMonitorBrightnessMethods) -MethodName WmiSetBrightness -Arguments @{{Timeout=1;Brightness={v}}}")),
            "screen timeout": Setting("screen off sleep timeout minutes idle blank lock", "0-300", lambda: "unknown (minutes)", lambda v: ["powercfg", "/change", "monitor-timeout-ac", v]),
            "timezone": Setting("timezone time zone clock region", "text", _out("tzutil", "/g"), lambda v: ["tzutil", "/s", v]),
            "wallpaper": Setting("wallpaper background desktop picture", "text",
                                 _out(*_powershell("(Get-ItemProperty 'HKCU:\\Control Panel\\Desktop').WallPaper")), _wallpaper),
        }
    interface, touchpad = "org.gnome.desktop.interface", "org.gnome.desktop.peripherals.touchpad"
    return {
        "dark mode": Setting("dark mode theme black light mode", "on/off", _gsettings(interface, "color-scheme", "'prefer-dark'", "'default'")[0],
                             lambda v: ["sh", "-c", f"gsettings set {interface} color-scheme {'prefer-dark' if v == 'on' else 'default'} && gsettings set {interface} gtk-theme {'Yaru-dark' if v == 'on' else 'Yaru'}"]),
        "night light": Setting("night light blue light filter warm screen eyes", "on/off", *_gsettings("org.gnome.settings-daemon.plugins.color", "night-light-enabled")),
        "brightness": Setting("brightness screen brighter dimmer", "1-100", _out(*_POWER, "org.freedesktop.DBus.Properties.Get", "org.gnome.SettingsDaemon.Power.Screen", "Brightness", pattern=r"<(\d+)>"),
                              lambda v: [*_POWER, "org.freedesktop.DBus.Properties.Set", "org.gnome.SettingsDaemon.Power.Screen", "Brightness", f"<int32 {v}>"]),
        "volume": Setting("volume sound louder quieter speaker", "0-100", _out("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@", pattern=r"([\d.]+)", scale=100),
                          lambda v: ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{v}%"]),
        "mute": Setting("mute silent sound off unmute", "on/off", lambda: "on" if "MUTED" in _run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"]).stdout else "off",
                        lambda v: ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if v == "on" else "0"]),
        "wifi": Setting("wifi wi-fi wireless internet", "on/off", lambda: {"enabled": "on"}.get(_run(["nmcli", "radio", "wifi"]).stdout.strip(), "off"),
                        lambda v: ["nmcli", "radio", "wifi", v]),
        "bluetooth": Setting("bluetooth", "on/off", lambda: "off" if "Soft blocked: yes" in _run(["rfkill", "list", "bluetooth"]).stdout else "on",
                             lambda v: ["rfkill", "unblock" if v == "on" else "block", "bluetooth"]),
        "do not disturb": Setting("do not disturb notifications silence popups banners focus", "on/off", *_gsettings("org.gnome.desktop.notifications", "show-banners", "false", "true")),
        "screen timeout": Setting("screen off blank idle timeout minutes sleep", "0-300", _out("gsettings", "get", "org.gnome.desktop.session", "idle-delay", pattern=r"uint32 (\d+)", scale=1 / 60),
                                  lambda v: ["gsettings", "set", "org.gnome.desktop.session", "idle-delay", str(int(v) * 60)]),
        "text size": Setting("text size font bigger smaller large scaling percent", "50-300", _out("gsettings", "get", interface, "text-scaling-factor", scale=100),
                             lambda v: ["gsettings", "set", interface, "text-scaling-factor", str(int(v) / 100)]),
        "battery percentage": Setting("show battery percentage percent top bar", "on/off", *_gsettings(interface, "show-battery-percentage")),
        "natural scrolling": Setting("natural reverse scrolling touchpad direction", "on/off", *_gsettings(touchpad, "natural-scroll")),
        "tap to click": Setting("tap to click touchpad", "on/off", *_gsettings(touchpad, "tap-to-click")),
        "dock always visible": Setting("dock taskbar always visible hide autohide", "on/off", *_gsettings("org.gnome.shell.extensions.dash-to-dock", "dock-fixed")),
        "timezone": Setting("timezone time zone clock region", "text", _out("timedatectl", "show", "-p", "Timezone", "--value"), lambda v: ["timedatectl", "set-timezone", v]),
        "wallpaper": Setting("wallpaper background desktop picture", "text", _out("gsettings", "get", "org.gnome.desktop.background", "picture-uri"), _wallpaper),
    }


def settings_text() -> str:
    return ", ".join(f"{name} ({s.values})" for name, s in _settings().items())


def plan_setting(name: str, value: str) -> Plan | str:
    """No value: just say how it is now."""
    settings, name = _settings(), name.strip().lower()
    if name not in settings:
        names = list(settings)
        found = Index(f"{n} {s.words}" for n, s in settings.items()).search(name, 1)
        if not found:
            raise ValueError(f"I have no setting called '{name}'. I know: {settings_text()}. For others use how_to and run_command.")
        name = names[found[0][0]]
    setting, value = settings[name], value.strip().strip("\"'")
    now = setting.read()
    if not value:
        return f"{name} is {now}"
    if setting.values == "on/off":
        value = {"true": "on", "1": "on", "enable": "on", "enabled": "on", "false": "off", "0": "off", "disable": "off", "disabled": "off"}.get(value.lower(), value.lower())
        if value not in ("on", "off"):
            raise ValueError(f"{name} can be on or off")
    elif "-" in setting.values:
        low, high = map(int, setting.values.split("-"))
        number = re.fullmatch(r"([+-]?)(\d+)\s*(%|percent|minutes?|min)?", value.lower())
        if not number:
            raise ValueError(f"{name} needs a number from {low} to {high}")
        step = int(number[2]) * (-1 if number[1] == "-" else 1)
        value = str(max(low, min(high, int(now) + step if number[1] and now.isdigit() else step)))
    elif name == "timezone" and not re.fullmatch(r"[A-Za-z0-9 ._+/()-]{2,60}", value):
        raise ValueError("a time zone looks like Asia/Kolkata")
    if value == now:
        return f"{name} is already {now}"
    argv = setting.write(value)
    shown = " ".join(argv) if len(" ".join(argv)) < 300 else argv[0] + " ..."
    return Plan(f"Change {name} from {now} to {value}.\nCommand: {shown}", argv, lambda: f"{name} is {setting.read()} (it was {now})")
