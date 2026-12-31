"""His own Chrome (ADR 046). The extension in extension/ holds the other end and lets TRAVO at its own tabs only.

Playwright already knows how to work a browser, and core/browser.py is built on it. So this file only plays the
browser towards Playwright: the few questions about the browser as a whole are answered here, and everything about
a tab is passed on to the extension.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import re
import secrets
from collections.abc import Awaitable, Callable
from pathlib import Path

from core.config import get_settings

EXTENSION = "agbpegmdfhbmfacafkneimpjdjflfigm"  # follows from the key in extension/manifest.json; a web page cannot claim this origin
ORIGIN = f"chrome-extension://{EXTENSION}"
# Here every click and field is asked for, not only the ones that look like paying.
MONEY = re.compile(r"(^|[.-])(\w*bank\w*|onlinesbi|sbi|paytm|phonepe|bhimupi|zerodha|groww|upstox|kite|razorpay|paypal|coinbase|binance|wazirx)\.|(^|\.)(pay|wallet|payments)\.google\.", re.I)
Send = Callable[[dict], Awaitable[None]]

_extension: Send | None = None
_client: Send | None = None  # Playwright
_token = ""
_halted = False  # he pressed Cancel or turned it off while a job was using it
_ids = itertools.count(1)
_waiting: dict[int, asyncio.Future] = {}
_targets: dict[int, str] = {}  # the tabs in use, and what Chrome calls each
_children: dict[str, int] = {}  # sessions inside a tab, such as frames of another site: which tab


class Unavailable(ValueError):
    pass


def connected() -> bool:
    return _extension is not None


def money(site: str) -> bool:
    return bool(MONEY.search(site))


def halted() -> bool:
    return _halted


def resume() -> None:
    global _halted
    _halted = False


# ---------- the sites he allowed, for this and later jobs ----------

def _sites_file() -> Path:
    return Path(get_settings().data_dir) / "chrome-sites.json"


def allowed_sites() -> set[str]:
    try:
        return set(json.loads(_sites_file().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def allow(site: str) -> None:
    if site and not money(site):
        _sites_file().parent.mkdir(parents=True, exist_ok=True)
        _sites_file().write_text(json.dumps(sorted(allowed_sites() | {site}), indent=1), encoding="utf-8")


def forget_sites() -> None:
    _sites_file().unlink(missing_ok=True)


def address(port: int) -> str:
    """Where Playwright finds his Chrome: a new secret each time, so nothing else on this computer can use it."""
    global _token
    _token = secrets.token_urlsafe(32)
    return f"ws://127.0.0.1:{port}/chrome/tabs/{_token}"


def valid(token: str) -> bool:
    global _token
    good = bool(_token) and secrets.compare_digest(token.encode(), _token.encode())
    if good:
        _token = ""  # once
    return good


async def _ask(**message) -> dict:  # noqa: ANN003
    if _extension is None or _halted and message["do"] != "stop":
        raise Unavailable("his Chrome is not connected, or he stopped it")
    number = next(_ids)
    answer = _waiting[number] = asyncio.get_running_loop().create_future()
    try:
        await _extension({"id": number, **message})
        return await asyncio.wait_for(answer, 60)
    except TimeoutError as exc:
        raise Unavailable("his Chrome did not answer") from exc
    finally:
        _waiting.pop(number, None)


# ---------- the extension's side ----------

async def serve_extension(send: Send, receive: Callable[[], Awaitable[str]], hang_up: Callable[[], Awaitable[None]]) -> None:
    global _extension, _halted
    _extension = send
    try:
        while True:
            await _from_extension(json.loads(await receive()))
    finally:
        if _extension is send:
            _extension = None
            _halted = _halted or _client is not None
            for answer in _waiting.values():
                if not answer.done():
                    answer.set_exception(Unavailable("his Chrome was closed, or he turned the extension off"))
            await hang_up()


async def _from_extension(m: dict) -> None:
    global _halted
    if "id" in m:
        answer = _waiting.get(m["id"])
        if answer and not answer.done():
            answer.set_exception(Unavailable(m["error"])) if "error" in m else answer.set_result(m["result"])
    elif "attached" in m:
        _targets[m["attached"]] = m["info"]["targetId"]
        await _tell({"method": "Target.attachedToTarget", "params": {"sessionId": f"tab-{m['attached']}", "waitingForDebugger": False, "targetInfo": m["info"] | {"attached": True, "browserContextId": "his"}}})
    elif "stopped" in m:
        _halted = _halted or _client is not None
    elif "detached" in m:
        await _tell({"method": "Target.detachedFromTarget", "params": {"sessionId": f"tab-{m['detached']}", "targetId": _targets.pop(m["detached"], "")}})
    elif "event" in m:
        if m["event"] == "Target.attachedToTarget":
            _children[m["params"]["sessionId"]] = m["tab"]
        await _tell({"method": m["event"], "params": m.get("params") or {}, "sessionId": m.get("session") or f"tab-{m['tab']}"})


async def _tell(message: dict) -> None:
    if _client is not None:
        try:
            await _client(message)
        except Exception:  # noqa: BLE001 - it has just gone
            pass


# ---------- Playwright's side ----------

async def serve_client(send: Send, receive: Callable[[], Awaitable[str]]) -> None:
    global _client
    _client, jobs = send, set()
    _children.clear()
    _targets.clear()
    try:
        while True:
            m = json.loads(await receive())
            job = asyncio.create_task(_reply(send, m))  # a click may wait for a dialog that a later message closes
            jobs.add(job)
            job.add_done_callback(jobs.discard)
    finally:
        for job in jobs:
            job.cancel()
        if _client is send:
            _client = None
            if connected():
                try:
                    await _ask(do="stop")
                except ValueError:
                    pass


async def _reply(send: Send, m: dict) -> None:
    session = {"sessionId": m["sessionId"]} if m.get("sessionId") else {}
    try:
        out = {"result": await _command(m["method"], m.get("params") or {}, m.get("sessionId"))}
    except ValueError as exc:
        out = {"error": {"code": -32000, "message": str(exc)}}
    try:
        await send({"id": m["id"], **session, **out})
    except Exception:  # noqa: BLE001 - it has just gone
        pass


async def _command(method: str, params: dict, session: str | None) -> dict:
    if session:
        if session.startswith("tab-"):
            return await _ask(do="send", tab=int(session[4:]), method=method, params=params)
        if session not in _children:
            raise Unavailable("that frame is gone")
        return await _ask(do="send", tab=_children[session], session=session, method=method, params=params)
    if method == "Browser.getVersion":
        return {"protocolVersion": "1.3", "product": "Chrome/145.0.0.0", "revision": "", "userAgent": "", "jsVersion": ""}
    if method == "Target.setAutoAttach":
        await _ask(do="start")
        return {}
    if method == "Target.getTargetInfo":
        return {"targetInfo": {"targetId": "browser", "type": "browser", "title": "", "url": "", "attached": True, "canAccessOpener": False}}
    if method == "Target.createTarget":
        return await _ask(do="open")
    if method == "Browser.setDownloadBehavior":
        return {}  # what he downloads in his own browser goes where it always goes
    raise Unavailable(f"{method} is not available in his Chrome")
