"""TRAVO in his own Chrome: a real Chrome with the real extension, a real server between them, and pages served here."""
import asyncio
import json
import re
import shutil
import socket
import sys
from pathlib import Path

import pytest
import uvicorn

from api.main import app
from core import browser, chrome
from core.config import get_settings
from tests.test_browser_agent import job, number, real, shop  # noqa: F401 - shop is a fixture

EXTENSION = Path(__file__).parent.parent / "extension"


def test_the_extension_is_who_the_server_expects():
    import base64
    import hashlib
    key = base64.b64decode(json.loads((EXTENSION / "manifest.json").read_text())["key"])
    assert "".join(chr(97 + int(c, 16)) for c in hashlib.sha256(key).hexdigest()[:32]) == chrome.EXTENSION


def test_money_sites_are_known():
    for site in ("netbanking.hdfcbank.com", "retail.onlinesbi.sbi", "paytm.com", "www.icicibank.com", "pay.google.com"):
        assert chrome.money(site), site
    for site in ("www.google.com", "amazon.in", "mail.google.com", "github.com", "linkedin.com"):
        assert not chrome.money(site), site


@pytest.fixture
async def his(tmp_path, monkeypatch):
    """His Chrome with one tab of his own, connected to a TRAVO on another port."""
    from playwright.async_api import async_playwright
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    monkeypatch.setenv("TRAVO_API_PORT", str(port))
    monkeypatch.setenv("TRAVO_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    chrome.resume()
    copy = tmp_path / "extension"
    shutil.copytree(EXTENSION, copy)
    for name in ("worker.js", "manifest.json"):
        (copy / name).write_text((copy / name).read_text().replace("127.0.0.1:8000", f"127.0.0.1:{port}"))
    server = uvicorn.Server(uvicorn.Config(app, port=port, lifespan="off", log_level="error"))
    running = asyncio.create_task(server.serve())
    async with async_playwright() as p:
        window = await p.chromium.launch(headless=True, executable_path=browser._executable(), ignore_default_args=["--disable-extensions"], args=["--enable-unsafe-extension-debugging"])
        session = await window.new_browser_cdp_session()
        await session.send("Extensions.loadUnpacked", {"path": str(copy)})
        for _ in range(100):
            if chrome.connected():
                break
            await asyncio.sleep(0.1)
        assert chrome.connected()
        yield session, port
        await browser.stop()
        await window.close()
    server.should_exit = True
    await running
    chrome.resume()
    get_settings.cache_clear()


async def tabs(session):
    return [t["url"] for t in (await session.send("Target.getTargets"))["targetInfos"] if t["type"] == "page"]


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="tested on Linux")


@real
async def test_works_in_his_chrome_in_its_own_tab(his, shop):  # noqa: F811
    session, port = his
    await session.send("Target.createTarget", {"url": shop[0] + "/kettle"})
    await browser.begin()
    page = await browser.open_url(shop[0])
    assert browser.in_his_chrome() and "Page: Shop" in page and "Shadow button" in page and "Frame button" in page
    assert len(browser._context.pages) == 1  # his own tab is open next to it, and cannot be seen
    assert "pressed in frame" in await browser.click(number(page, "Frame button"))
    page = await browser.glance()
    assert "answered with Cancel" in await browser.click(number(page, "Ask me"))
    page = await browser.glance()
    await browser.type_into(number(page, "Search kettles"), "red one")
    assert "'q': ['red one']" in await browser.move("enter")
    page = await browser.open_url(shop[0])
    page = await browser.find("new tab")
    page = await browser.click(number(page, "In a new tab"))
    assert "a new tab opened" in page and "Rs 900" in page
    with pytest.raises(ValueError, match="TRAVO itself"):
        await browser.open_url(f"http://127.0.0.1:{port}/")
    await browser.finish()
    assert not browser.in_his_chrome() and shop[0] + "/" in await tabs(session)  # the tabs stay
    await browser.begin()
    assert "Rs 900" in await browser.glance() or "Shop" in await browser.glance()  # and the next job finds them


@real
async def test_his_cookies_cannot_be_asked_for(his, shop):  # noqa: F811
    await browser.begin()
    await browser.open_url(shop[0])
    with pytest.raises(Exception, match="not available|not allowed"):
        await browser._context.cookies()
    with pytest.raises(chrome.Unavailable, match="not allowed"):
        await chrome._ask(do="send", tab=next(iter(chrome._targets)), method="Network.getCookies", params={})
    with pytest.raises(chrome.Unavailable, match="not a tab of TRAVO"):
        await chrome._ask(do="send", tab=999999, method="Page.reload", params={})


@real
async def test_nobody_else_can_use_the_sockets(his):
    from websockets.asyncio.client import connect
    from websockets.exceptions import WebSocketException
    _, port = his
    chrome.address(port)
    for path, origin in (("extension", None), ("extension", "https://evil.example"), ("extension", chrome.ORIGIN), ("tabs/guess", None), (f"tabs/{chrome._token}", "https://evil.example")):
        with pytest.raises(WebSocketException):  # the third: one is connected already
            async with connect(f"ws://127.0.0.1:{port}/chrome/{path}", origin=origin) as ws:
                await ws.recv()


@real
async def test_a_site_is_asked_for_once_ever_and_buying_every_time(his, shop, session):  # noqa: F811
    work, asked, _ = await job(session, ("browse_open", shop[0], ""), ("browse_find", "city", ""), ("browse_type", "#1", "Jaipur"))
    assert len(asked) == 1 and "in your own Chrome, now and in later jobs" in asked[0], [s["result"] for s in work.steps]
    assert chrome.allowed_sites() == {"127.0.0.1"}
    work, asked, _ = await job(session, ("browse_open", shop[0], ""), ("browse_find", "buy", ""), ("browse_click", "#1", ""))
    assert len(asked) == 1 and "This may send, buy or change something" in asked[0]
    work, asked, _ = await job(session, ("browse_open", shop[0], ""), ("browse_find", "password", ""), ("browse_type", "#1", "x"))
    assert not asked and "only he may fill this in" in work.steps[2]["result"]
    chrome.forget_sites()
    work, asked, _ = await job(session, ("browse_open", shop[0] + "/kettle", ""), answer=False)
    assert len(asked) == 1 and "refused" in work.steps[0]["result"]


@real
async def test_when_he_stops_it_the_job_does_not_go_on_elsewhere(his, shop, monkeypatch):  # noqa: F811
    await browser.begin()
    await browser.open_url(shop[0])
    await chrome._from_extension({"stopped": 1})
    with pytest.raises(ValueError, match="he stopped you"):
        await browser.open_url(shop[0])
    await browser.begin()  # the next job may
    assert "Page: Shop" in await browser.open_url(shop[0])
