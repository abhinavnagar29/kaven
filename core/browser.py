"""A real browser the agent can use, in a window he can watch (ADR 018, 045), on Playwright.

After every action the agent gets the page as a person would take it in: where it is, what it says, and the
things that can be clicked or filled in, each with a number. Three kinds of thing are told apart by code:

  secret   passwords, card numbers, one-time codes: never filled in by TRAVO. He does it, in the same window
  commits  sends, buys, posts, deletes, or submits a form: he is asked every time
  free     links, menus, search boxes, ordinary fields: he is asked once for each site and job

With the extension (core/chrome.py) this happens in his own Chrome, in TRAVO's tabs. Without it, in a window with a
profile of its own.
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from core import chrome
from core.config import get_settings

MAX_TEXT, GLANCE, MAX_ELEMENTS = 4000, 900, 40

_playwright = None
_context = None
_his = None  # the connection to his own Chrome, if that is what is used
_page = None
_elements: list["Element"] = []
_notes: list[str] = []  # what happened by itself: a dialog, a new tab, a download


@dataclass(frozen=True)
class Element:
    frame: object
    index: int
    kind: str
    label: str
    risk: str  # free | commits | secret
    value: str = ""

    def line(self, n: int) -> str:
        return f"#{n} <{self.kind}> {self.label}" + (f" = {self.value!r}" if self.value else "") + ("" if self.risk == "free" else f" ({'only he may fill this' if self.risk == 'secret' else 'asks him first'})")


# Runs in the page. It keeps the elements themselves, so a number means the same thing until the next look.
LOOK = r"""
() => {
  const out = [], keep = window.__travo = [];
  const words = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const SECRET = /passw|passcode|\bpin\b|\bcvv\b|\bcvc\b|card.?(number|no)|security code|one.?time|\botp\b|verification code|secret|iban|aadhaa?r|account number/i;
  const COMMITS = /\b(pay|buy|order|check ?out|purchase|send|post|publish|tweet|submit|delete|remove|confirm|transfer|subscribe|unsubscribe|sign ?up|register|create account|accept|agree|allow|donate|book|reserve|apply|save|place|proceed|deactivate|withdraw|invite|share|follow|like|comment|reply|cancel (order|booking|subscription))\b/i;
  const name = (e) => {
    const by = (e.getAttribute('aria-labelledby') || '').split(/\s+/).map((id) => id && document.getElementById(id)?.textContent).join(' ');
    return words(e.getAttribute('aria-label') || by || (e.labels && [...e.labels].map((l) => l.textContent).join(' ')) || (e.matches('input,textarea,select') ? '' : e.innerText) ||
      e.placeholder || e.title || e.querySelector?.('img[alt]')?.alt || (e.type === 'submit' || e.type === 'button' ? e.value : '') || e.name || e.id || '').slice(0, 90);
  };
  const walk = (root) => {
    for (const e of root.querySelectorAll('*')) {
      if (e.shadowRoot) walk(e.shadowRoot);
      if (!e.matches('a[href],button,input:not([type=hidden]),textarea,select,summary,[role=button],[role=link],[role=menuitem],[role=tab],[role=option],[role=checkbox],[role=combobox],[role=searchbox],[contenteditable=""],[contenteditable=true],[onclick]')) continue;
      if (e.disabled || e.getAttribute('aria-disabled') === 'true' || e.closest('[aria-hidden=true],[inert]')) continue;
      const box = e.getBoundingClientRect(), style = getComputedStyle(e);
      if (box.width < 2 || box.height < 2 || style.visibility === 'hidden' || style.opacity === '0') continue;
      const type = (e.type || '').toLowerCase(), field = e.matches('input,textarea,select,[contenteditable],[role=combobox],[role=searchbox]') && !['submit', 'button', 'image', 'reset', 'checkbox', 'radio'].includes(type);
      const label = name(e), form = e.form || e.closest('form'), hints = [type, e.name, e.id, e.autocomplete, label, e.placeholder].join(' ');
      let risk = 'free';
      if (field && (type === 'password' || /cc-|one-time|password/.test(e.autocomplete || '') || SECRET.test(hints))) risk = 'secret';
      else if (type === 'file') risk = 'secret';
      else if (!field && !e.matches('a[href]') && (COMMITS.test(label) || (form && (type === 'submit' || type === 'image' || (e.tagName === 'BUTTON' && !e.getAttribute('type'))) && (form.method || '').toLowerCase() === 'post'))) risk = 'commits';
      else if (e.matches('a[href]') && /\b(delete|unsubscribe|log ?out|sign ?out|remove|confirm|pay now|buy now)\b/i.test(label)) risk = 'commits';
      const kind = field ? (e.tagName === 'SELECT' ? 'choice' : 'field') : type === 'checkbox' || type === 'radio' ? type : e.matches('a[href],[role=link]') ? 'link' : 'button';
      if (!label && kind !== 'field') continue;
      keep.push(e);
      out.push({ index: keep.length - 1, kind, label, risk, seen: box.bottom > 0 && box.top < innerHeight && box.right > 0 && box.left < innerWidth,
        value: risk === 'secret' ? '' : kind === 'choice' ? words(e.selectedOptions[0]?.text) : field ? words(e.value ?? e.innerText).slice(0, 60) : type === 'checkbox' || type === 'radio' ? (e.checked ? 'on' : 'off') : '' });
    }
  };
  walk(document);
  return out;
}
"""


def _executable() -> str | None:
    return next(filter(None, map(shutil.which, ("google-chrome", "chromium", "brave-browser", "chrome"))), None)


def _closed_to_it() -> re.Pattern:
    """TRAVO's own ports. A page that could reach them could approve its own requests."""
    ports = {get_settings().api_port, 8000, 8080, 8443, get_settings().db_port}
    return re.compile(rf"^[a-z]+://(localhost|[^/:]*\.localhost|127\.[\d.]+|0\.0\.0\.0|\[::1?\]|\[::ffff:[^\]]+\]):({'|'.join(map(str, ports))})(/|$)", re.I)


def in_his_chrome() -> bool:
    return _his is not None


async def begin() -> None:
    """A job is about to use the browser: his own Chrome if it is connected, otherwise the separate window."""
    chrome.resume()
    if in_his_chrome() != chrome.connected() or in_his_chrome() and not _his.is_connected():
        await stop()


async def finish() -> None:
    """The job is over: let go of his Chrome. The tabs stay open, and Chrome's yellow bar goes away."""
    if in_his_chrome():
        await stop()


def refuse_address(url: str) -> None:
    if _closed_to_it().match(url):
        raise ValueError("that is TRAVO itself: it does not use its own page")


async def _ensure_page():  # noqa: ANN202
    page = await _any_page()
    refuse_address(page.url)  # he, or a link, may have taken the tab there
    return page


async def _any_page():  # noqa: ANN202
    global _playwright, _context, _page, _his
    if chrome.halted():  # not on in another window behind his back
        raise ValueError("he stopped you in Chrome. Do not use the browser again in this job")
    if _context is not None and _page is not None and not _page.is_closed():
        return _page
    if _context is not None:
        try:
            _use(_context.pages[-1] if _context.pages else await _context.new_page())
            return _page
        except Exception:  # noqa: BLE001 - he closed the window
            await stop()
    from playwright.async_api import async_playwright

    _playwright = await async_playwright().start()
    if chrome.connected():
        try:
            _his = await _playwright.chromium.connect_over_cdp(chrome.address(get_settings().api_port), timeout=20_000)
            _context = _his.contexts[0]
            _context.set_default_timeout(10_000)
            await _context.route(_closed_to_it(), lambda route: route.abort())
            _context.on("page", _use)
            _use(_context.pages[-1] if _context.pages else await _context.new_page())
            return _page
        except Exception as exc:  # noqa: BLE001
            await stop()
            raise ValueError(f"his Chrome did not let TRAVO in: {str(exc).splitlines()[0][:200]}") from exc
    profile = Path(os.environ.get("TRAVO_BROWSER_PROFILE") or Path.home() / ".local/share/travo/browser")
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    _context = await _playwright.chromium.launch_persistent_context(
        str(profile), headless=os.environ.get("TRAVO_BROWSER_HEADLESS") == "1", executable_path=_executable(),
        viewport=None if os.environ.get("TRAVO_BROWSER_HEADLESS") != "1" else {"width": 1200, "height": 800}, accept_downloads=False)
    _context.set_default_timeout(10_000)
    await _context.route(_closed_to_it(), lambda route: route.abort())
    _context.on("page", _use)
    _use(_context.pages[0] if _context.pages else await _context.new_page())
    return _page


def _use(page) -> None:  # noqa: ANN001
    global _page
    if _page is not None and page is not _page:
        _notes.append("a new tab opened, and this is it")
    _page = page
    page.on("dialog", lambda d: (_notes.append(f"the page asked: {d.message[:200]!r}. It was answered with Cancel"), asyncio.ensure_future(d.dismiss())))
    page.on("download", lambda d: _notes.append(f"a download of {d.suggested_filename} was stopped: he can start it himself"))


async def stop() -> None:
    """Close the window. Safe to call whether or not one is open."""
    global _playwright, _context, _page, _his
    for thing, how in ((_his or _context, "close"), (_playwright, "stop")):
        if thing is not None:
            try:
                await getattr(thing, how)()
            except Exception:  # noqa: BLE001 - already gone is fine
                pass
    _playwright = _context = _page = _his = None
    _elements.clear()
    _notes.clear()


# ---------- seeing ----------

async def _settle(page) -> None:  # noqa: ANN001
    """Pages go on loading after a click. Wait until they are quiet, but not long."""
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=8000)
        await page.wait_for_load_state("networkidle", timeout=2500)
    except Exception:  # noqa: BLE001 - some pages are never quiet
        pass


async def _look() -> list[tuple[Element, bool]]:
    page, found = await _ensure_page(), []
    for frame in page.frames[:8]:
        try:
            for e in await frame.evaluate(LOOK):
                found.append((Element(frame, e["index"], e["kind"], e["label"], e["risk"], e["value"]), e["seen"]))
        except Exception:  # noqa: BLE001 - a frame that went away, or a foreign one that refuses
            continue
    return found


def _number(found: list[Element]) -> str:
    _elements[:] = found[:MAX_ELEMENTS]
    return "\n".join(e.line(n) for n, e in enumerate(_elements, 1)) or "nothing to click or fill in"


async def _text() -> str:
    page = await _ensure_page()
    text = await page.evaluate("() => { const m = document.querySelector('main, article, [role=main]'); const t = (m && m.innerText.length > 200 ? m : document.body)?.innerText || ''; return t; }")
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t]+", " ", text)).strip()


async def glance() -> str:
    """The page as it is now: what every action answers with."""
    await _settle(await _ensure_page())
    page = await _ensure_page()  # again: another tab may have opened meanwhile
    found, text = await _look(), await _text()
    found.sort(key=lambda f: not f[1])  # what is on the screen first
    notes = "".join(f"({n})\n" for n in dict.fromkeys(_notes))
    _notes.clear()
    more = f"\n(and {len(found) - MAX_ELEMENTS} more: browse_find)" if len(found) > MAX_ELEMENTS else ""
    return f"{notes}Page: {await page.title()}\nAddress: {page.url}\nIt says: {text[:GLANCE]}{' ...' if len(text) > GLANCE else ''}\n\nYou can use:\n{_number([e for e, _ in found])}{more}"


async def open_url(url: str) -> str:
    url = url.strip()
    if "://" not in url:
        url = ("http://" if re.match(r"(localhost|127\.)", url) else "https://") + url
    if urlparse(url).scheme not in ("http", "https"):
        raise ValueError("only web pages can be opened here")
    refuse_address(url)
    page = await _any_page()
    try:
        response = await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"the page did not open: {str(exc).splitlines()[0][:200]}") from exc
    status = f"The site answered with error {response.status}\n" if response and response.status >= 400 else ""
    return status + await glance()


async def read_text(start: str = "") -> str:
    """The whole text of the page, a part at a time. start: words to begin at."""
    text = await _text()
    at = text.lower().find(start.strip().lower()) if start.strip() else 0
    if at < 0:
        return f"'{start}' is not on this page. It begins: {text[:500]}"
    part = text[at:at + MAX_TEXT]
    rest = len(text) - at - len(part)
    return part + (f"\n[{rest} more characters: browse_read again, input = the last words above]" if rest > 0 else "") or "(no text on this page)"


async def find(query: str) -> str:
    """Things to use whose label holds the words, anywhere on the page."""
    words = query.lower().split()
    found = [e for e, _ in await _look()]
    hits = [e for e in found if all(w in f"{e.label} {e.kind} {e.value}".lower() for w in words)] or [e for e in found if any(w in e.label.lower() for w in words if len(w) > 2)]
    return _number(hits) if hits else f"nothing on this page is called '{query}'. Try browse_read, or browse_move: scroll down"


# ---------- acting ----------

def element(ref: str) -> Element:
    match = re.match(r"\s*#?(\d+)", ref)
    if not match or not 0 < int(match[1]) <= len(_elements):
        raise ValueError(f"'{ref}' is not a number from the last look at the page")
    return _elements[int(match[1]) - 1]


def site() -> str:
    return (urlparse(_page.url).hostname or "") if _page is not None and not _page.is_closed() else ""


async def _handle(ref: str):  # noqa: ANN202
    chosen = element(ref)
    handle = (await chosen.frame.evaluate_handle("(i) => window.__travo?.[i]?.isConnected ? window.__travo[i] : null", chosen.index)).as_element()  # type: ignore[attr-defined]
    if handle is None:
        raise ValueError("the page has changed since: look again with browse_find")
    return handle


async def describe(ref: str) -> str:
    e = element(ref)
    return f"{e.kind} '{e.label}' on {site()}"


async def click(ref: str) -> str:
    handle = await _handle(ref)
    await handle.scroll_into_view_if_needed(timeout=3000)
    try:
        await handle.click(timeout=5000)
    except Exception:  # noqa: BLE001 - often a cookie banner lies on top
        covered = await handle.evaluate("(e) => { const b = e.getBoundingClientRect(), t = document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2); return t && t !== e && !e.contains(t) && !t.contains(e) ? (t.innerText || t.className || t.tagName).toString().slice(0, 80) : ''; }")
        if covered:
            raise ValueError(f"something lies over it: '{covered}'. Close that first") from None
        raise ValueError("it could not be clicked") from None
    await asyncio.sleep(0.3)  # a new tab, if there is one, takes a moment to appear
    return await glance()


async def type_into(ref: str, text: str) -> str:
    chosen, handle = element(ref), await _handle(ref)
    if chosen.risk == "secret":
        raise ValueError("only he may fill this in: use browse_ask_him")
    if chosen.kind == "choice":
        options = await handle.evaluate("(e) => [...e.options].map((o) => o.text.trim())")
        wanted = next((o for o in options if o.lower() == text.strip().lower()), None) or next((o for o in options if text.strip().lower() in o.lower()), None)
        if wanted is None:
            raise ValueError(f"it offers: {', '.join(options[:40])}")
        await handle.select_option(label=wanted)
    elif chosen.kind == "field":
        try:
            await handle.fill(text)
        except Exception:  # noqa: BLE001 - some editors only listen to keys
            await handle.click()
            await _page.keyboard.type(text)
    else:
        raise ValueError(f"that is a {chosen.kind}, not something to type into")
    return await glance()


_PROVIDERS = {"google": r"google", "apple": r"apple", "facebook": r"facebook|meta\b", "github": r"github",
             "microsoft": r"microsoft|outlook|live\.com", "linkedin": r"linkedin", "phone": r"\bphone\b|\bmobile\b|\botp\b"}


async def sign_in_methods() -> dict:
    """What this login page offers: which providers ("Continue with Google"), and whether it takes a password here
    or only an email (a link or code sent to the inbox)."""
    found = [e for e, _ in await _look()]
    _elements[:] = found[:MAX_ELEMENTS]
    providers = {}
    for name, pat in _PROVIDERS.items():
        hit = next((e for e in found if e.kind in ("button", "link") and re.search(pat, e.label, re.I)
                    and re.search(rf"(continue|sign ?in|log ?in|sign ?up|with|use|via)\b", e.label, re.I)), None)
        if hit:
            providers[name] = hit.index
    has_pw = any(e.risk == "secret" and e.kind == "field" and re.search(r"pass|pin|otp|code", e.label, re.I) for e in found)
    has_email = any(e.kind == "field" and re.search(r"e-?mail|user ?name|mobile|phone|account", e.label, re.I) for e in found)
    return {"providers": providers, "password": has_pw, "email_only": has_email and not has_pw}


async def sign_in_with(provider: str) -> str:
    """Click "Continue with <provider>". In his own Chrome he is already signed in there, so it finishes on its own."""
    found = [e for e, _ in await _look()]
    pat = _PROVIDERS.get(provider, re.escape(provider))
    button = next((e for e in found if e.kind in ("button", "link") and re.search(pat, e.label, re.I)
                   and re.search(r"(continue|sign ?in|log ?in|sign ?up|with|use|via)\b", e.label, re.I)), None)
    if button is None:
        raise ValueError(f"this page has no '{provider}' sign-in button")
    page = await _ensure_page()
    before = len(_context.pages) if _context else 1
    handle = (await button.frame.evaluate_handle("(i) => window.__travo?.[i]", button.index)).as_element()  # type: ignore[union-attr]
    await handle.click(timeout=5000)
    for _ in range(20):  # a chooser may open in a new tab, and close again once it is done
        await asyncio.sleep(0.3)
        if _context and len(_context.pages) != before:
            break
    await _settle(await _ensure_page())
    return await glance()


async def fill_email(email: str, submit: bool = True) -> str:
    """For a magic-link or code flow: put in his email and ask the site to send it. He reads the inbox himself."""
    found = [e for e, _ in await _look()]
    _elements[:] = found[:MAX_ELEMENTS]
    box = next((e for e in found if e.kind == "field" and re.search(r"e-?mail|user ?name|mobile|phone|account", e.label, re.I)), None)
    if box is None:
        raise ValueError("no email box on this page")
    await _fill(box, email)
    if submit:
        button = next((e for e in found if e.risk == "commits" and e.kind in ("button", "link")
                       and re.search(r"continue|next|send|sign ?in|log ?in|submit|get (link|code|otp)", e.label, re.I)), None)
        if button:
            await (await _page_handle(button)).click(timeout=5000)
        else:
            await (await _page_handle(box)).press("Enter")
        await _settle(await _ensure_page())
    return await glance()


async def sign_in(username: str, password: str, submit: bool = True) -> str:
    """Fill the current page's login box from the vault (password straight to the field, never through the model),
    then submit. Returns the page afterwards; the password is masked out of it, as it is of every look."""
    page = await _ensure_page()
    found = [e for e, _ in await _look()]
    _elements[:] = found[:MAX_ELEMENTS]
    secret = [e for e in found if e.risk == "secret" and e.kind == "field"]
    boxes = [e for e in found if e.kind == "field" and e.risk != "secret"]
    pw = next((e for e in secret if re.search(r"pass", f"{e.label}", re.I)), secret[0] if secret else None)
    if pw is None:
        raise ValueError("this page has no password box. Open the site's login page first")
    user = (next((e for e in boxes if re.search(r"user ?name|e-?mail|login|mobile|phone|account", e.label, re.I)), None)
            or next((e for e in boxes if e.index < pw.index), None))
    if user and username:
        await _fill(user, username)
    await _fill(pw, password)
    if not submit:
        return await glance()
    button = next((e for e in found if e.risk == "commits" and e.kind in ("button", "link")
                   and re.search(r"log ?in|sign ?in|continue|submit|next|proceed", e.label, re.I)), None)
    if button:
        await (await button.frame.evaluate_handle("(i) => window.__travo?.[i]", button.index)).as_element().click(timeout=5000)  # type: ignore[union-attr]
    else:
        await (await _page_handle(pw)).press("Enter")
    await _settle(page)
    return await glance()


async def _page_handle(e: "Element"):  # noqa: ANN202
    return (await e.frame.evaluate_handle("(i) => window.__travo?.[i]", e.index)).as_element()  # type: ignore[union-attr]


async def _fill(e: "Element", text: str) -> None:
    handle = await _page_handle(e)
    if handle is None:
        raise ValueError("the login box moved: open the login page again")
    try:
        await handle.fill(text)
    except Exception:  # noqa: BLE001 - some editors only take keystrokes
        await handle.click()
        await _page.keyboard.type(text)


async def enter_commits() -> bool:
    """Would Enter send a form that is more than a search?"""
    return await (await _ensure_page()).evaluate(
        "() => { const e = document.activeElement, f = e?.form || e?.closest?.('form'); if (!e || e === document.body) return false;"
        " if (e.isContentEditable || e.tagName === 'TEXTAREA') return true;"
        " return !!f && ((f.method || '').toLowerCase() === 'post' || !!f.querySelector('input[type=password]')) && !/search|query|\\bq\\b/i.test([e.type, e.name, e.role, e.placeholder, e.ariaLabel].join(' ')); }")


MOVES = "scroll down, scroll up, back, forward, reload, enter, escape"


async def move(what: str) -> str:
    page, what = await _ensure_page(), what.strip().lower()
    if what in ("scroll down", "down", "scroll", "scroll up", "up"):
        await page.mouse.move(400, 400)
        await page.evaluate("(n) => { const s = [...document.querySelectorAll('*')].filter((e) => e.scrollHeight > e.clientHeight + 200 && /auto|scroll/.test(getComputedStyle(e).overflowY)).sort((a, b) => b.clientHeight - a.clientHeight)[0];"
                            " if (document.scrollingElement.scrollHeight > innerHeight + 50 || !s) scrollBy(0, n * innerHeight * .85); else s.scrollBy(0, n * s.clientHeight * .85); }", -1 if "up" in what else 1)
        await asyncio.sleep(0.4)
        seen = await page.evaluate("() => { const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), out = []; let n; while ((n = w.nextNode()) && out.length < 400) { const t = n.textContent.trim(); if (!t) continue;"
                                   " const r = document.createRange(); r.selectNodeContents(n); const b = r.getBoundingClientRect(); if (b.width && b.bottom > 0 && b.top < innerHeight) out.push(t); } return out.join('\\n'); }")
        return f"Now on the screen:\n{seen[:1500]}\n\n{(await glance()).split('You can use:')[-1].strip()}"
    if what in ("back", "forward", "reload"):
        await getattr(page, {"back": "go_back", "forward": "go_forward", "reload": "reload"}[what])(wait_until="domcontentloaded", timeout=15_000)
    elif what in ("enter", "escape"):
        before = page.url
        await page.keyboard.press(what.capitalize())
        for _ in range(10):  # a search leaves this page after a moment, or changes it in place
            await asyncio.sleep(0.1)
            if page.url != before:
                break
    else:
        raise ValueError(f"input must be one of: {MOVES}")
    return await glance()


async def picture() -> bytes:
    return await (await _ensure_page()).screenshot(type="jpeg", quality=60)


# ---------- reading many pages, for research ----------

PAGE_TEXT = r"""
() => {
  const out = [], seen = new Set(), money = { INR: '₹', USD: '$', EUR: '€', GBP: '£' };
  const visit = (x) => {
    if (!x || typeof x !== 'object') return;
    if (Array.isArray(x)) return x.forEach(visit);
    if (/Product|Hotel|LodgingBusiness|Restaurant/.test([].concat(x['@type'] || '').join())) {
      const offers = [].concat(x.offers || []).filter(Boolean), r = x.aggregateRating;
      for (const o of offers.slice(0, 3)) {
        const p = o.price || o.lowPrice || o.priceSpecification?.price, c = o.priceCurrency || o.priceSpecification?.priceCurrency;
        const line = p && `${x.name}: ${money[c] || (c || '') + ' '}${Number(String(p).replace(/,/g, '')).toLocaleString('en-IN')}${/OutOfStock/.test(o.availability || '') ? ' (out of stock)' : ''}`;
        if (line && !seen.has(line)) { seen.add(line); out.push('Price given by the page itself: ' + line + '.'); }
      }
      if (r?.ratingValue) out.push(`Rating given by the page itself: ${x.name}: ${r.ratingValue} from ${r.reviewCount || r.ratingCount || '?'} ratings.`);
    }
    Object.values(x).forEach(visit);
  };
  for (const s of document.querySelectorAll('script[type="application/ld+json"]')) { try { visit(JSON.parse(s.textContent)); } catch {} }
  const main = document.querySelector('main, article, [role=main]');
  const text = (main && main.innerText.length > 800 ? main : document.body)?.innerText || '';
  return [...new Set(out)].slice(0, 12).join(' ') + '\n' + text;
}
"""
BLOCKED = re.compile(r"captcha|are you a (human|robot)|unusual traffic|access denied|enable javascript and cookies|verify you are human", re.I)


async def read_many(urls: list[str], seconds: float = 14) -> dict[str, str]:
    """The text of several pages at once, in a window nobody sees and with no logins: these are strangers' pages.
    A page that refuses, or wants proof of a human, is left out. TRAVO does not try to get around that."""
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        chrome = await p.chromium.launch(headless=True, executable_path=_executable())
        context = await chrome.new_context(accept_downloads=False, locale="en-IN", service_workers="block")
        await context.route(re.compile(r"\.(png|jpe?g|webp|gif|avif|mp4|webm|woff2?|ttf)(\?|$)", re.I), lambda route: route.abort())
        await context.route(_closed_to_it(), lambda route: route.abort())

        async def one(url: str) -> tuple[str, str]:
            page = await context.new_page()
            try:
                reply = await page.goto(url, wait_until="domcontentloaded", timeout=seconds * 1000)
                if reply is None or reply.status >= 400 or "html" not in reply.headers.get("content-type", "html"):
                    return url, ""
                await asyncio.sleep(1.2)  # prices are often filled in a moment later
                text = re.sub(r"\s+", " ", await page.evaluate(PAGE_TEXT)).strip()
                return url, "" if len(text) < 3000 and BLOCKED.search(text) else text[:30_000]
            except Exception:  # noqa: BLE001 - one bad page must not spoil the others
                return url, ""
            finally:
                await page.close()
        wanted = [u for u in urls if urlparse(u).scheme in ("http", "https") and not _closed_to_it().match(u)]
        try:
            return {u: t for u, t in await asyncio.wait_for(asyncio.gather(*map(one, wanted)), seconds * 2 + 5) if t}
        finally:
            await chrome.close()
