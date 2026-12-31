import subprocess

import pytest

from core import device


def test_unknown_check_is_refused_and_runs_nothing(monkeypatch):
    monkeypatch.setattr(device.subprocess, "run", lambda *a, **k: pytest.fail("ran a command"))
    for name in ["format c:", "wifi; del x", "netsh wlan show profiles key=clear", ""]:
        with pytest.raises(ValueError):
            device.check(name)


def test_check_runs_the_fixed_command_without_a_shell(monkeypatch):
    seen = {}

    def fake(command, **kw):
        seen.update(command=command, kw=kw)
        return subprocess.CompletedProcess(command, 0, "SSID : home\n\n", "")

    monkeypatch.setattr(device.subprocess, "run", fake)
    assert device.check(" WiFi ") == "SSID : home"
    assert seen["command"] == device.CHECKS["wifi"] and not seen["kw"].get("shell")


def test_no_check_reveals_wifi_passwords_or_changes_settings():
    text = " ".join(" ".join(c) for checks in (device.WINDOWS, device.LINUX) for c in checks.values()).lower()
    for word in ("key=clear", " set ", "set-", " add ", "delete", "connect", "remove-", "disable", "enable"):
        assert word not in text
