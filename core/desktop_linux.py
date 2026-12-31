"""Linux side of core/desktop.py: the same few window and element methods, over AT-SPI, the accessibility
layer that screen readers use. It reaches controls by name and works on X11 and Wayland alike.

AT-SPI's Python bindings belong to the system Python (package gir1.2-atspi-2.0), not to TRAVO's
environment, so the lower half of this file runs there as a small helper process and the upper half
talks to it, one JSON line each way.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading


class Element:
    def __init__(self, helper: "Desktop", info: dict) -> None:
        self._helper, self._id, self._info = helper, info["id"], info

    def window_text(self) -> str:
        return self._info["name"]

    def friendly_class_name(self) -> str:
        return self._info["role"]

    def is_visible(self) -> bool:
        return self._info["visible"]

    def set_focus(self) -> None:
        self._helper.ask("focus", self._id)

    def click_input(self) -> None:
        self._helper.ask("click", self._id)

    def type_keys(self, text: str, with_spaces: bool = True) -> None:
        self._helper.ask("type", self._id, text)

    def descendants(self) -> list["Element"]:
        return [Element(self._helper, e) for e in self._helper.ask("children", self._id)]


class Desktop:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._process = subprocess.Popen(["/usr/bin/python3", __file__], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)

    def alive(self) -> bool:
        return self._process.poll() is None

    def ask(self, *request):
        with self._lock:
            try:
                self._process.stdin.write(json.dumps(request) + "\n")
                self._process.stdin.flush()
                reply = json.loads(self._process.stdout.readline())
            except (OSError, ValueError) as exc:
                raise ValueError("desktop access is not available (install gir1.2-atspi-2.0)") from exc
        if "error" in reply:
            raise ValueError(reply["error"])
        return reply["ok"]

    def windows(self) -> list[Element]:
        return [Element(self, w) for w in self.ask("windows")]


_shared: Desktop | None = None


def connect() -> Desktop:
    """One helper is kept, because the elements it found live inside it."""
    global _shared
    if _shared is None or not _shared.alive():
        _shared = Desktop()
    return _shared


def _helper() -> None:
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi

    known: list = []

    def describe(node) -> dict:
        known.append(node)
        states = node.get_state_set()
        return {"id": len(known) - 1, "name": node.get_name() or "", "role": node.get_role_name(),
                "visible": states.contains(Atspi.StateType.SHOWING)}

    def children(node):
        return filter(None, (node.get_child_at_index(i) for i in range(node.get_child_count())))

    def windows():
        known.clear()
        return [describe(w) for app in children(Atspi.get_desktop(0)) for w in children(app)
                if w.get_role() in (Atspi.Role.FRAME, Atspi.Role.DIALOG, Atspi.Role.WINDOW, Atspi.Role.ALERT)]

    def descend(index):
        found, queue = [], list(children(known[index]))
        while queue and len(found) < 2000:
            node = queue.pop(0)
            try:
                found.append(describe(node))
                queue.extend(children(node))
            except gi.repository.GLib.Error:  # it closed while we were looking
                continue
        return found

    def click(index):
        node = known[index]
        if not node.get_n_actions() or not node.do_action(0):
            raise ValueError(f"'{node.get_name()}' cannot be clicked")

    def type_text(index, text):
        node = known[index]
        if not node.get_state_set().contains(Atspi.StateType.EDITABLE):
            raise ValueError(f"'{node.get_name()}' is not a text field")
        if not node.get_editable_text_iface().insert_text(node.get_text_iface().get_caret_offset(), text, len(text.encode())):
            raise ValueError("the text was not accepted")

    actions = {"windows": windows, "children": descend, "click": click, "type": type_text,
               "focus": lambda i: bool(known[i].get_component_iface() and known[i].get_component_iface().grab_focus())}
    for line in sys.stdin:
        name, *args = json.loads(line)
        try:
            reply = {"ok": actions[name](*args)}
        except Exception as exc:  # noqa: BLE001 - reported to the caller
            reply = {"error": str(exc) or type(exc).__name__}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    _helper()
