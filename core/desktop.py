"""Full-desktop control through the accessibility layer: UI Automation on Windows (ADR 019), AT-SPI on Linux.

No vision, no screenshots sent to the model: the local model is text-only. Elements are matched and
clicked by name/role instead, exactly like core/browser.py's find()/#N refs for a web page. Every
click or type waits for the owner's Approve click (core.agent._approve_then), because this can reach
any open window, not just a browser tab.
"""
from __future__ import annotations

import sys

MAX_ITEMS = 40
MAX_NAME = 80

_focused = None  # the last-focused top-level window
_elements: list = []  # its matched descendants from the last desktop_find, indexed by ref


def _desktop():
    if sys.platform == "linux":
        from core import desktop_linux
        return desktop_linux.connect()
    from pywinauto import Desktop
    return Desktop(backend="uia")


def list_windows() -> str:
    names = [w.window_text().strip() for w in _desktop().windows() if w.window_text().strip()]
    return "\n".join(f"- {n}" for n in names[:MAX_ITEMS]) or "no open windows"


def focus(title: str) -> str:
    global _focused, _elements
    title = title.strip()
    if not title:
        raise ValueError("say which window, e.g. part of its title")
    matches = [w for w in _desktop().windows() if title.lower() in w.window_text().lower()]
    if not matches:
        raise ValueError(f"no open window matches '{title}' (try desktop_list_windows)")
    window = matches[0]
    window.set_focus()
    _focused, _elements = window, []
    return f"focused: {window.window_text()}"


def find(query: str) -> str:
    global _elements
    if _focused is None:
        raise ValueError("focus a window first with desktop_focus")
    query = query.strip().lower()
    items = []
    for el in _focused.descendants():
        try:
            if not el.is_visible():
                continue
            name = (el.window_text() or "").strip()
            role = el.friendly_class_name()
        except Exception:  # noqa: BLE001 - a stale or odd control is just skipped
            continue
        if not name or (query and query not in name.lower()):
            continue
        items.append((el, role, name))
        if len(items) >= MAX_ITEMS:
            break
    _elements = [el for el, _, _ in items]
    if not items:
        return "no matching elements in the focused window"
    return "\n".join(f"#{i} <{role}> {name[:MAX_NAME]}" for i, (_, role, name) in enumerate(items))


def _element(ref: str):
    ref = ref.strip()
    if not ref.startswith("#") or not ref[1:].isdigit() or int(ref[1:]) >= len(_elements):
        raise ValueError(f"'{ref}' is not a current element: run desktop_find again")
    return _elements[int(ref[1:])]


def describe(ref: str) -> str:
    el = _element(ref)
    where = _focused.window_text() if _focused is not None else "?"
    return f"{ref}: <{el.friendly_class_name()}> {el.window_text()[:MAX_NAME]!r} in '{where}'"


def click(ref: str) -> str:
    _element(ref).click_input()
    return f"clicked {ref}"


def type_into(ref: str, text: str) -> str:
    el = _element(ref)
    el.set_focus()
    el.type_keys(text, with_spaces=True)
    return f"typed into {ref}"
