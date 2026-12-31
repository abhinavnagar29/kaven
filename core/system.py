"""Which computer is this? TRAVO runs on Windows and on Linux (this laptop has both), and says and does the
right thing on each: the shell it writes for, the paths, how software is installed, how things are opened.
"""
from __future__ import annotations

import getpass
import os
import platform
import shutil
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class System:
    name: str  # "Ubuntu 24.04.4 LTS", "Windows 11"
    family: str  # linux | windows
    shell: str  # bash | PowerShell
    prompt: str  # what a terminal shows before a command: "me@laptop" or "PS"
    home: str
    advice: str  # for the model: how commands differ here

    def facts(self) -> str:
        return (f"You are running on {self.name}, right now. Its shell is {self.shell} and his home folder is {self.home}.\n{self.advice}")


LINUX_ADVICE = """Write commands and paths for {name}, never for Windows: / in paths, no drive letters, no PowerShell or cmd.
{packages}Services: systemctl (his own: systemctl --user). Open a file or page: xdg-open. Find files: find, grep -r.
Commands that need sudo cannot ask for his password here: give him the exact line to run in his own terminal."""

WINDOWS_ADVICE = """Write commands and paths for Windows, never for Linux: PowerShell syntax, \\ in paths, drive letters, no bash or sudo.
Install software: winget install NAME. Services: Get-Service. Open a file or page: Start-Process.
Commands that need administrator rights cannot ask for them here: tell him to run them in an elevated PowerShell."""

_MANAGERS = {"apt": "sudo apt install NAME", "dnf": "sudo dnf install NAME", "pacman": "sudo pacman -S NAME", "zypper": "sudo zypper install NAME"}


def _linux() -> System:
    try:
        release = platform.freedesktop_os_release()
    except OSError:
        release = {}
    name = release.get("PRETTY_NAME", "Linux")
    manager = next((m for m in _MANAGERS if shutil.which(m)), None)
    extra = " or snap" if shutil.which("snap") else ""
    packages = f"Install software: {_MANAGERS[manager]}{extra}. " if manager else ""
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")[-1]
    session = os.environ.get("XDG_SESSION_TYPE", "")
    if desktop:
        name += f", {desktop}" + (f" on {session.upper() if session == 'x11' else session.title()}" if session in ("x11", "wayland") else "")
    return System(name, "linux", "bash", f"{getpass.getuser()}@{platform.node()}", str(Path.home()),
                  LINUX_ADVICE.format(name=release.get("NAME", "Linux"), packages=packages))


def _windows() -> System:
    # Windows 11 still calls itself version 10; only its build number tells
    build = int(platform.version().split(".")[-1] or 0)
    name = f"Windows {'11' if build >= 22000 else platform.release()}"
    return System(name, "windows", "PowerShell", "PS", str(Path.home()), WINDOWS_ADVICE)


@lru_cache
def current() -> System:
    return _linux() if sys.platform == "linux" else _windows()
