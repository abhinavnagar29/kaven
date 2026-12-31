"""TRAVO API: local-only FastAPI app (bound to 127.0.0.1 by the start script and config guard).

Routes (Milestone 1):
  GET  /                      Control Centre web page
  GET  /login, POST /login    login page and password check; POST /logout (ADR 020, off unless
                               TRAVO_AUTH_PASSWORD is set)
  GET  /health                API, model and database status (no login required, so a watchdog can poll it)
  POST /chat                  streaming chat (no memory writes); escalates to an external model
                               for a narrow set of categories (ADR 013), tagged "[answered via ...]";
                               auto-starts a background agent job instead for multi-step requests (ADR 024)
  POST /terminal              run a command he typed, in bash or PowerShell; GET /system says which (ADR 033)
  /vault/...                  his documents, encrypted; never shown to a model (ADR 039)
  GET  /phone, /trip          the phone app, and what it keeps for places without internet (ADR 040)
  GET  /models/stats          speed, failures and cost of each model (ADR 032)
  POST /voice/transcribe       audio bytes -> text (Whisper, offline, ADR 022)
  POST /voice/speak            text -> WAV audio (offline Windows voices, ADR 022)
  POST /capture               note -> structured records (+ inbox for low confidence)
  POST /ask                   question -> answer from stored records, with sources
  POST /agent                 start a background job, on a project folder if "repo" is given (ADR 015, 030);
                               GET /agent/{id} for progress; POST /agent/{id}/apply takes over its diff
  GET  /inbox                 pending proposals
  POST /inbox/{id}/confirm    apply a proposal
  POST /inbox/{id}/reject     discard a proposal
  GET  /tasks, /projects      lists for the UI
  PATCH /tasks/{id}           change status (done, dropped, ...)
  POST /training/examples     save a reviewed chat exchange as fine-tuning data
  GET  /training/stats        how many examples are saved
"""
from __future__ import annotations

import asyncio
import collections
import importlib.util
import json
import os
import re
import httpx
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import quote, unquote, urlparse

from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from brain import research
from brain import router as escalation_router
from brain.providers import GenerationParams, Message, ModelProvider, ModelProviderError, local_provider
from brain.gateway import Breaker, Gateway, Route, Served, report
from brain.providers.external import external_provider
from brain.providers.search import SearchError
from core import (agent, auth, browser, capture, chrome, commands, intent, project, recall, sandbox, system, terminal,
                  training, travel, vault, voice, weather, trip)
from core.config import get_settings
from core.profile import core_profile
from memory import writes
from memory.db import get_session
from memory.schema.models import Person, Project, Proposal, Task

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = [ROOT / "brain" / "prompts" / name for name in ("system.md", "private.md")]  # private.md: his own additions, if any
SYSTEM_PROMPT = "\n\n".join(p.read_text(encoding="utf-8") for p in PROMPTS if p.is_file())
UI_FILE = ROOT / "ui" / "index.html"
LOGIN_FILE = ROOT / "ui" / "login.html"
MODEL_DOWN = ("The model is not running. Start it with ops/travo start." if sys.platform == "linux"
              else "The model is not running. Start it with ops\\scripts\\start-model.ps1")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    app.state.provider = local_provider(s)
    app.state.gateway = Gateway(s.data_dir / "logs" / "gateway.jsonl")
    app.state.local_breaker, app.state.outside = Breaker(), {}
    app.state.health, app.state.health_lock = (float("-inf"), None, {}), asyncio.Lock()
    app.state.shell, app.state.for_phone = terminal.Shell(), collections.deque(maxlen=10)
    try:
        yield
    finally:
        vault.vault.lock()
        app.state.shell.stop()
        project.stop_all()
        await app.state.provider.aclose()
        for p, _ in app.state.outside.values():
            await p.aclose()


app = FastAPI(title="TRAVO", version="0.2.0", lifespan=lifespan)
# A website can point its own name at 127.0.0.1 to reach this API; only these names are answered.
# TRAVO_EXTRA_HOSTS adds e.g. a phone's LAN address (ADR 021) once api_host is opened beyond loopback.
_extra_hosts = [h.strip() for h in get_settings().extra_hosts.split(",") if h.strip()]
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver", *_extra_hosts])


@app.middleware("http")
async def enforce_login(request: Request, call_next):  # noqa: ANN001 - Starlette's own signature
    """No password set (TRAVO_AUTH_PASSWORD): open on localhost, exactly as before (ADR 020).
    Once set, every request needs a valid session, except the login page and endpoint themselves."""
    if not auth.required() and request.url.hostname not in LAPTOP:
        # reached under another name (a phone, Tailscale, the home network): never without a password
        return JSONResponse({"detail": "Set TRAVO_AUTH_PASSWORD in .env before using TRAVO from another device."}, status_code=403)
    if not auth.required() or request.url.path in ("/login", "/health", "/phone/sw.js", "/phone/app.webmanifest", "/phone/icon.svg", "/phone/icon.png", "/phone/trust.crt"):
        return await call_next(request)
    if auth.verify_session(request.cookies.get(auth.COOKIE)):
        return await call_next(request)
    if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
        return FileResponse(LOGIN_FILE, headers={"Cache-Control": "no-cache"})
    return JSONResponse({"detail": "Login required."}, status_code=401)


LAPTOP = ("127.0.0.1", "localhost", "testserver")  # names under which only this machine reaches TRAVO


def outside_route(name: str) -> Route:
    """Made on first use and kept, so its connection and its circuit breaker last between requests."""
    s = get_settings()
    if name not in app.state.outside:
        p = external_provider(name, s.escalation_key(name) or "")
        app.state.outside[name] = p, Route(name, p.stream, {"anthropic": s.anthropic_price, "deepseek": s.deepseek_price}[name])
    return app.state.outside[name][1]


def get_provider(request: Request) -> ModelProvider:
    return request.app.state.provider


async def require_model(provider: ModelProvider = Depends(get_provider)) -> ModelProvider:
    if not await provider.health():
        raise HTTPException(503, MODEL_DOWN)
    return provider


def get_session_factory() -> Callable[[], Iterator[Session]]:
    """Background jobs outlive the request, so they open their own database session."""
    return get_session


# ---------- pages, login and health ----------

@app.get("/", include_in_schema=False)
def ui() -> FileResponse:
    return FileResponse(UI_FILE, headers={"Cache-Control": "no-cache"})  # always pick up UI updates


@app.get("/login", include_in_schema=False)
def login_page() -> FileResponse:
    return FileResponse(LOGIN_FILE, headers={"Cache-Control": "no-cache"})


class LoginRequest(BaseModel):
    password: str = Field(min_length=1, max_length=200)


@app.post("/login")
def login(body: LoginRequest, request: Request, response: Response) -> dict:
    client = request.client.host if request.client else "unknown"
    if auth.locked_out(client):
        raise HTTPException(429, f"Too many attempts. Wait {auth.LOCKOUT_MINUTES} minutes.")
    if not auth.check_password(body.password):
        auth.record_failure(client)
        raise HTTPException(401, "Wrong password.")
    response.set_cookie(auth.COOKIE, auth.create_session(), max_age=auth.SESSION_DAYS * 86400,
                        httponly=True, samesite="lax")
    return {"ok": True}


@app.post("/logout")
def logout(request: Request, response: Response) -> dict:
    auth.end_session(request.cookies.get(auth.COOKIE))
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


HEALTH_SECONDS = 2.0  # pages and phones ask all the time; one real check answers all who ask within this


@app.get("/health")
async def health(provider: ModelProvider = Depends(get_provider),
                 factory: Callable[[], Iterator[Session]] = Depends(get_session_factory)) -> dict:
    def database() -> str:
        sessions = factory()
        try:
            next(sessions).execute(text("SELECT 1"))
            return "ok"
        except Exception:  # noqa: BLE001 - report, don't crash the health check
            return "unreachable"
        finally:
            sessions.close()

    state = app.state
    async with state.health_lock:
        if time.monotonic() - state.health[0] > HEALTH_SECONDS or state.health[1] is not provider:
            # in a thread: waiting for the database here would freeze every other request
            db, model = await asyncio.gather(asyncio.to_thread(database), provider.health())
            state.health = time.monotonic(), provider, {"api": "ok", "model": "ok" if model else "unreachable", "database": db}
        return state.health[2]


# ---------- chat ----------

class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20_000)


class ChatRequest(BaseModel):
    messages: list[ChatTurn] = Field(min_length=1, max_length=100)
    thinking: bool = False
    position: str = Field(default="", max_length=40)  # "22.75,75.89" from the phone, only for "near me"


_RESEARCH = re.compile(r"\s*(please )?(do )?(research|search|google (?!interview|account|maps)|look up|find out|compare)\b|.*\b(gold|silver|petrol|diesel|dollar|bitcoin|share|stock)\b.*\b(price|rate)s?\b|.*\b(price|rate)s? of\b|.*\bnews\b", re.IGNORECASE)
_COMMAND_QUESTION = re.compile(r"\b(command|terminal|bash|shell|powershell|ubuntu|linux|windows|how (do|can|to)|install|cmd)\b", re.IGNORECASE)


def chat_system_prompt(session: Session, last_message: str) -> str:
    """Operating rules + the owner's core profile + stored records relevant to his latest message."""
    parts = [SYSTEM_PROMPT, system.current().facts()]
    profile = core_profile()
    if profile:
        parts.append("The owner's profile (from him):\n" + profile)
    if _COMMAND_QUESTION.search(last_message) and commands.lookup(last_message):
        parts.append("Commands that may help. Give the one for this computer; mention the other system only if he asks or compares:\n"
                     + commands.how_to(last_message))
    records = recall.retrieve(session, last_message, date.today())[:12]
    if records:
        parts.append(f"Today is {date.today():%A %Y-%m-%d}. Stored records that may be relevant:\n"
                     + "\n".join(r.text for r in records))
    return "\n\n".join(parts)


async def _travel_body(trip: dict, position: str) -> AsyncIterator[str]:
    """Places, directions and "where is": looked up, not made up by a model."""
    here = position if re.fullmatch(r"-?\d{1,2}(\.\d+)?,-?\d{1,3}(\.\d+)?", position) else ""
    try:
        if "where" in trip:
            yield await travel.about(trip["where"])
        elif "to" in trip:
            if trip.get("phone"):
                app.state.for_phone.append({"title": f"Navigate to {trip['to']}", "url": travel.directions_link(trip["to"], trip["by"])})
                yield "Sent to your phone: open TRAVO there and tap it.\n\n"
            if start := trip["from"] or here:
                yield travel.route_text(await travel.route(start, trip["to"], trip["by"]))
            else:
                yield f"Navigate to {trip['to']}: {travel.directions_link(trip['to'], trip['by'])}\nIt starts from where you are. On the phone it opens Google Maps."
        elif not (place := trip["near"] or here):
            yield "I do not know where you are. Name the place, or ask from the phone page, which can use its GPS."
        else:
            where, found, rated = await travel.near(place, trip["kind"], trip["km"])
            yield travel.places_text(where, trip["kind"], trip["km"], found, rated)
    except travel.TravelError as exc:
        yield f"[TRAVO error: {exc}]"


async def _trip_body(wanted: trip.Trip, provider: ModelProvider) -> AsyncIterator[str]:
    """The plan within seconds; then, one after another, what has to be read on the web."""
    try:
        text, sights = await trip.plan(wanted)
    except travel.TravelError as exc:
        yield f"[TRAVO error: {exc}]"
        return
    yield text
    key = get_settings().tavily_api_key
    for question in trip.questions(wanted, sights) if key and key.get_secret_value() else []:
        yield f"\n\nLooked up on the web: {question}\n"
        try:
            found = await research.research(provider, question, key.get_secret_value(), reader=browser.read_many)
            yield "\n".join([found["answer"], *(f"[{s['ref']}] {s['url']}" for s in found["sources"] if s["cited"])])
        except (SearchError, ModelProviderError) as exc:
            yield f"That did not work: {exc}"


@app.post("/chat", response_model=None)
async def chat(req: ChatRequest, request: Request, provider: ModelProvider = Depends(require_model),
               session: Session = Depends(get_session),
               factory: Callable[[], Iterator[Session]] = Depends(get_session_factory)
               ) -> StreamingResponse | JSONResponse:
    last, state = req.messages[-1].content, request.app.state

    for extra in answers_first:
        if (answer := extra(last, provider, lambda: chat_system_prompt(session, last), req.thinking)) is not None:
            return answer

    if (answers := vault.vault.answer(last)) is not None or vault.asked_for(last) or vault.asked_for(intent.mend(last)):
        # not a chat reply: the page shows it apart, hides it again, and never sends it back as part of the conversation
        return JSONResponse({"vault": {"open": vault.vault.is_open(), "exists": vault.vault.exists(), "answers": answers or []}})

    meant = intent.mend(last)  # only to decide where this goes
    if planned := trip.in_conversation([intent.mend(m.content) for m in req.messages if m.role == "user"][-12:]):
        session.close()
        return StreamingResponse(_trip_body(planned, provider), media_type="text/plain; charset=utf-8")

    if asked := travel.understand(meant):
        return StreamingResponse(_travel_body(asked, req.position), media_type="text/plain; charset=utf-8")

    if (place := weather.place_asked(meant)) is not None:
        async def weather_body() -> AsyncIterator[str]:
            try:
                yield f"[live weather]\n\n{await weather.weather(place)}" if place else "Which city?"
            except weather.WeatherError as exc:
                yield f"[TRAVO error: {exc}]"

        return StreamingResponse(weather_body(), media_type="text/plain; charset=utf-8")

    if escalation_router.needs_agent(meant):
        job = _launch_job(last, provider, factory)
        return JSONResponse({"agent_job": job["id"]}, status_code=202)

    about_me = escalation_router.is_personal(last)
    decision = escalation_router.decide(meant, about_me)
    settings = get_settings()

    shopping = research.shopping(meant)
    # A real-world fact (a product, a price, a place, anything current) is never answered from the 4B model's
    # memory: it goes to the browser. Only questions about the owner, and how-things-work, stay local.
    factual = not about_me and (research.looks_factual(meant) or decision.category == "current_info")
    wants_research = factual or bool(shopping) or bool(_RESEARCH.match(last))
    has_web = settings.tavily_api_key and settings.tavily_api_key.get_secret_value()
    if wants_research and has_web:
        tavily_key = settings.tavily_api_key.get_secret_value()

        async def searched_body() -> AsyncIterator[str]:
            try:
                result = await research.research(provider, last, tavily_key, reader=browser.read_many)
                escalation_router.log_escalation(last, decision, answered=True, kind="search")
                cites = "\n".join(f"[{s['ref']}] {s['url']}" for s in result["sources"] if s["cited"])
                tail = f"\n\n{cites}" if cites else ""
                yield f"[searched the web]\n\n{result['answer']}{tail}"
            except SearchError as exc:
                escalation_router.log_escalation(last, decision, answered=False, kind="search")
                yield f"\n[TRAVO error searching the web: {exc}]"

        return StreamingResponse(searched_body(), media_type="text/plain; charset=utf-8")

    context = Message("system", chat_system_prompt(session, last))
    if factual and not has_web:  # the web is the only honest source for this, and it is not configured
        async def say_no_web() -> AsyncIterator[str]:
            yield ("I can only answer this from the web, and web search is not switched on, so I will not guess. "
                   "Set TRAVO_TAVILY_API_KEY (and a Google Maps key for places), or ask me to open the pages in your Chrome.")
        return StreamingResponse(say_no_web(), media_type="text/plain; charset=utf-8")
    session.close()  # give the database connection back: the answer may take a minute
    local = Route("local", lambda _: provider.stream([context] + [Message(t.role, t.content) for t in req.messages],
                                                     GenerationParams(thinking=req.thinking)), breaker=state.local_breaker)
    outside = [outside_route(name) for name in decision.providers] if decision.escalate else []
    # Only the bare question goes out, unless he chose otherwise. The local model always gets the full context.
    question = [context, Message("user", last)] if settings.escalate_with_context else [Message("user", last)]

    async def body() -> AsyncIterator[str]:
        try:
            async for piece in state.gateway.ask(question, [*outside, local], cache=bool(outside) and not settings.escalate_with_context):
                if not isinstance(piece, Served):
                    yield piece
                elif outside:
                    left = piece.route != "local"
                    if not piece.cached:
                        escalation_router.log_escalation(last, decision, answered=left, provider=piece.route if left else None)
                    yield (f"[answered via {piece.route}{', saved answer' if piece.cached else ''}]\n\n" if left
                           else "[the outside models did not answer, so this is the local model]\n\n")
        except ModelProviderError as exc:
            yield f"\n[TRAVO error: {exc}]"

    return StreamingResponse(body(), media_type="text/plain; charset=utf-8")


@app.get("/models/stats")
def model_stats() -> list[dict]:
    """For each model: requests, answers, time to first token (p50, p95), tokens and cost."""
    return report(get_settings().data_dir / "logs" / "gateway.jsonl")


# ---------- agent ----------

class AgentRequest(BaseModel):
    goal: str = Field(min_length=1, max_length=2000)
    repo: str = Field(default="", max_length=500)  # a project folder: makes this a coding job


_running: dict[str, asyncio.Task] = {}  # one job at a time: one small GPU
_approvals: dict[tuple[str, int], asyncio.Future] = {}  # commands waiting for the owner
_inboxes: dict[str, list[str]] = {}  # messages sent to a running job, picked up before its next step
APPROVAL_TIMEOUT_S = 600
_changes: dict[str, agent.Coding] = {}  # finished coding jobs whose diff was not applied yet


def _expert() -> agent.Expert | None:
    """The outside models, for a job that is stuck. Same switch and keys as escalated chat questions (ADR 013)."""
    s = get_settings()
    names = [n for n in ("anthropic", "deepseek") if s.escalation_key(n)] if s.allow_escalation else []
    if not names:
        return None

    async def ask(question: str) -> str:
        answer = [p async for p in app.state.gateway.ask([Message("user", question)], [outside_route(n) for n in names])]
        escalation_router.log_escalation(question, escalation_router.RouteDecision(True, "agent_help", names[0], "asked by a job, approved by him"),
                                         answered=True, provider=answer[0].route)
        return "".join(answer[1:])

    return ask


async def _sandbox_ready(job: agent.Job, approve: Callable) -> bool:
    """A coding job cannot start without the sandbox. Ask to turn it on, and say why if that fails."""
    if await asyncio.to_thread(sandbox.isolated):
        return True
    job.status, job.pending = "waiting", {"step": 0, "description": sandbox.ASK}
    agent.save(job)
    problem = "Coding needs the sandbox, and you said no. Nothing was run."
    try:
        if await approve(0):
            job.status, job.pending, job.activity = "running", None, "waiting for your password on the laptop"
            agent.save(job)
            await asyncio.to_thread(sandbox.turn_on)
            return True
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        problem = f"Coding needs the sandbox: {exc}."
    job.status, job.result, job.pending, job.activity = "failed", problem, None, ""
    agent.save(job)
    return False


def _launch_job(goal: str, provider: ModelProvider,
                factory: Callable[[], Iterator[Session]], repo: str = "") -> dict:
    if _running:
        raise HTTPException(409, "A job is already running. Wait for it to finish.")
    job = agent.Job(goal=goal, repo=repo)
    tools = None
    if repo:
        if sys.platform != "linux":
            raise HTTPException(503, "Coding needs the sandbox, and the sandbox needs Linux.")
        try:
            tools = agent.Coding(Path(repo).expanduser(), Path(tempfile.mkdtemp(prefix="travo-code-")))
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc
    agent.save(job)
    inbox: list[str] = []
    _inboxes[job.id] = inbox

    async def approve(step: int) -> bool:
        answer = _approvals[(job.id, step)] = asyncio.get_running_loop().create_future()
        try:
            return await asyncio.wait_for(answer, APPROVAL_TIMEOUT_S)
        except TimeoutError:
            return False
        finally:
            _approvals.pop((job.id, step), None)

    async def work() -> None:
        nonlocal tools
        if isinstance(tools, agent.Coding) and not await _sandbox_ready(job, approve):
            tools.discard()
            _running.pop(job.id, None)
            _inboxes.pop(job.id, None)
            return
        sessions = factory()
        session = next(sessions)
        tools = tools or agent.Everyday(job, session, approve, expert=_expert())
        try:
            await agent.run(job, provider, session, inbox=inbox, tools=tools)
        finally:
            sessions.close()
            await browser.finish()
            if isinstance(tools, agent.Coding):
                if job.diff:
                    _changes[job.id] = tools
                else:
                    tools.discard()
            _running.pop(job.id, None)
            _inboxes.pop(job.id, None)

    _running[job.id] = asyncio.create_task(work())
    return {"id": job.id, "status": job.status}


@app.post("/agent", status_code=202)
async def start_agent(req: AgentRequest, provider: ModelProvider = Depends(require_model),
                      factory: Callable[[], Iterator[Session]] = Depends(get_session_factory)) -> dict:
    return _launch_job(req.goal, provider, factory, req.repo.strip())


@app.get("/agent")
def agent_running() -> dict:
    """The job in progress, so a reloaded page can pick it up again."""
    return {"id": next(iter(_running), None)}


@app.post("/agent/{job_id}/stop")
async def stop_job(job_id: str) -> dict:
    task = _running.get(job_id)
    if task is None:
        raise HTTPException(409, "That job is not running.")
    terminal.stop_current()
    await browser.stop()
    task.cancel()
    await asyncio.wait([task])
    _running.pop(job_id, None)
    _inboxes.pop(job_id, None)
    job = json.loads(agent.job_path(job_id).read_text(encoding="utf-8"))
    if job["status"] in ("running", "waiting"):  # cancelled before it began
        job.update(status="stopped", result="You stopped this job.", pending=None, activity="")
        agent.job_path(job_id).write_text(json.dumps(job), encoding="utf-8")
    return {"status": job["status"]}


class Approval(BaseModel):
    step: int
    approve: bool


@app.post("/agent/{job_id}/approval")
async def approve_command(job_id: str, body: Approval) -> dict:
    answer = _approvals.get((job_id, body.step))
    if answer is None or answer.done():
        raise HTTPException(409, "That command is no longer waiting.")
    answer.set_result(body.approve)
    return {"ok": True}


@app.post("/agent/{job_id}/apply")
def apply_changes(job_id: str) -> dict:
    """The one click a coding job needs: copy its changes into the real project."""
    tools = _changes.get(job_id)
    if tools is None:
        raise HTTPException(409, "There are no changes waiting for this job.")
    try:
        files = tools.apply()
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    _changes.pop(job_id).discard()
    path = agent.job_path(job_id)
    path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | {"applied": True}), encoding="utf-8")
    return {"applied": files}


class AgentMessage(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@app.post("/agent/{job_id}/message")
def message_job(job_id: str, body: AgentMessage) -> dict:
    if job_id not in _running:
        raise HTTPException(409, "That job is not running.")
    for (jid, step), future in list(_approvals.items()):
        if jid == job_id and not future.done():
            future.set_result(False)  # a new instruction overrides whatever it was about to run
    _inboxes.setdefault(job_id, []).append(body.text)
    return {"ok": True}


@app.get("/agent/{job_id}")
def agent_job(job_id: str) -> dict:
    if not job_id.isalnum() or not agent.job_path(job_id).is_file():
        raise HTTPException(404, "No such job")
    job = json.loads(agent.job_path(job_id).read_text(encoding="utf-8"))
    if job["status"] in ("running", "waiting") and job_id not in _running:
        job["status"], job["result"], job["pending"] = "failed", "TRAVO was restarted while this job was running.", None
    return job


# ---------- this computer and its terminal (ADR 033) ----------

@app.get("/system")
def this_computer() -> dict:
    here = system.current()
    return {"name": here.name, "family": here.family, "shell": here.shell, "prompt": here.prompt, "home": here.home,
            "cwd": str(app.state.shell.cwd), "sandbox": sandbox.isolated(),
            "chrome": chrome.connected(), "extension": str(Path(__file__).resolve().parent.parent / "extension")}


def _from_our_page(request: Request) -> None:
    """Another website must not be able to type here. Browsers always send Origin with a cross-site POST."""
    if request.url.path.startswith("/terminal") and request.url.hostname not in LAPTOP:
        raise HTTPException(403, "The terminal works only on the laptop itself.")
    origin = request.headers.get("origin")
    if origin and urlparse(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "Only TRAVO's own page may do this.")


def _only_from(ws: WebSocket, origin: str | None) -> bool:
    """Logins cover pages, not sockets, so sockets check who is calling. A web page cannot hide or change its origin."""
    return ws.url.hostname in LAPTOP and ws.headers.get("origin") == origin


@app.websocket("/chrome/extension")
async def chrome_extension(ws: WebSocket) -> None:
    if not _only_from(ws, chrome.ORIGIN) or chrome.connected():
        await ws.close(1008)
        return
    await ws.accept()
    try:
        await chrome.serve_extension(ws.send_json, ws.receive_text, browser.finish)
    except (WebSocketDisconnect, RuntimeError):
        pass


@app.websocket("/chrome/tabs/{token}")
async def chrome_tabs(ws: WebSocket, token: str) -> None:
    if not _only_from(ws, None) or not chrome.valid(token):
        await ws.close(1008)
        return
    await ws.accept()
    try:
        await chrome.serve_client(ws.send_json, ws.receive_text)
    except (WebSocketDisconnect, RuntimeError):
        pass


@app.post("/sandbox/on", dependencies=[Depends(_from_our_page)])
def turn_on_sandbox() -> dict:
    try:
        return {"message": sandbox.turn_on()}
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(409, str(exc)) from exc


# ---------- phone & network, from the laptop's own page (ADR 050) ----------

def _laptop_only(request: Request) -> None:
    _from_our_page(request)
    if request.url.hostname not in LAPTOP:
        raise HTTPException(403, "This can only be done on the laptop itself.")


def _sh(*args: str, timeout: float = 15) -> str:
    try:
        return subprocess.run(args, cwd=str(ROOT), capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _network_state() -> dict:
    active = _sh("nmcli", "-t", "-f", "NAME", "connection", "show", "--active").split("\n")
    hotspot = "travo-hotspot" in active
    lan = ""
    for line in _sh("ip", "-4", "-o", "addr", "show", "up").splitlines():
        p = line.split()
        if len(p) > 3 and p[1].startswith(("wl", "en", "eth")) and not p[3].startswith(("10.42.", "172.16.")):
            lan = p[3].split("/")[0]
            break
    ts = ""
    try:
        import json as _j
        d = _j.loads(_sh("tailscale", "status", "--json", timeout=6) or "{}")
        if d.get("BackendState") == "Running":
            ts = (d.get("Self") or {}).get("DNSName", "").rstrip(".")
    except Exception:  # noqa: BLE001
        pass
    door = systemd_active("travo-phone")
    addr = {}
    if hotspot:
        addr["hotspot"] = "https://10.42.0.1:8443/phone"
    if lan and door:
        addr["same Wi-Fi"] = f"https://{lan}:8443/phone"
    if ts:
        addr["anywhere (Tailscale)"] = f"https://{ts}/phone"
    return {"hotspot": hotspot, "phone_door": door, "addresses": addr}


def systemd_active(unit: str) -> bool:
    return subprocess.run(["systemctl", "--user", "is-active", "--quiet", unit]).returncode == 0


@app.get("/network", dependencies=[Depends(_laptop_only)])
def network() -> dict:
    out = _network_state()
    if out["hotspot"]:
        out["hotspot_ssid"] = "TRAVO"
        out["hotspot_pass"] = _sh("nmcli", "-s", "-g", "802-11-wireless-security.psk", "connection", "show", "travo-hotspot")
    return out


class HotspotToggle(BaseModel):
    on: bool


@app.post("/network/hotspot", dependencies=[Depends(_laptop_only)])
def toggle_hotspot(body: HotspotToggle) -> dict:
    out = _sh("bash", "ops/travo", "hotspot", *([] if body.on else ["off"]), timeout=50)
    if body.on and not _network_state()["hotspot"]:
        raise HTTPException(409, (out.splitlines()[-1] if out else "the hotspot did not start") or "the hotspot did not start")
    return network()


@app.get("/network/qr", dependencies=[Depends(_laptop_only)])
def network_qr(what: str) -> Response:
    state = _network_state()
    if what == "wifi":
        if not state["hotspot"]:
            raise HTTPException(409, "the hotspot is off")
        pw = _sh("nmcli", "-s", "-g", "802-11-wireless-security.psk", "connection", "show", "travo-hotspot")
        text = f"WIFI:S:TRAVO;T:WPA;P:{pw};;"
    elif what in state["addresses"]:
        text = state["addresses"][what]
    else:
        raise HTTPException(422, "no such thing to show")
    png = subprocess.run(["qrencode", "-o", "-", "-s", "6", "-m", "2", text], capture_output=True, timeout=10).stdout
    if not png:
        raise HTTPException(503, "qrencode is not installed")
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})


class TerminalCommand(BaseModel):
    command: str = Field(min_length=1, max_length=20_000)


@app.post("/terminal", dependencies=[Depends(_from_our_page)])
def run_in_terminal(body: TerminalCommand) -> StreamingResponse:
    shell = app.state.shell
    if shell.busy():
        raise HTTPException(409, "A command is still running. Stop it first.")
    return StreamingResponse(shell.run(body.command), media_type="text/plain; charset=utf-8")


@app.post("/terminal/stop", dependencies=[Depends(_from_our_page)])
def stop_terminal() -> dict:
    return {"stopped": app.state.shell.stop()}


# ---------- capture and inbox ----------

class CaptureRequest(BaseModel):
    text: str = Field(min_length=1, max_length=5000)


@app.post("/capture")
async def capture_note(req: CaptureRequest, provider: ModelProvider = Depends(require_model),
                       session: Session = Depends(get_session)) -> dict:
    known = list(session.scalars(select(Project.name).where(Project.deleted_at.is_(None))))
    try:
        proposal = await capture.propose(provider, req.text, known)
    except capture.CaptureError as exc:
        raise HTTPException(422, f"{exc}. Nothing was saved; try rephrasing.") from exc
    except ModelProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    return capture.file_proposal(session, proposal, req.text, capture.source_tag())


@app.get("/inbox")
def inbox(session: Session = Depends(get_session)) -> list[dict]:
    rows = session.scalars(select(Proposal).where(Proposal.status == "pending").order_by(Proposal.created_at))
    return [{"id": str(p.id), "item": p.item, "confidence": p.confidence, "input_text": p.input_text} for p in rows]


def _proposal(session: Session, pid: uuid.UUID) -> Proposal:
    p = session.get(Proposal, pid)
    if not p:
        raise HTTPException(404, "No such proposal")
    if p.status != "pending":
        raise HTTPException(409, "This proposal was already decided")
    return p


@app.post("/inbox/{pid}/confirm")
def confirm(pid: uuid.UUID, session: Session = Depends(get_session)) -> dict:
    return {"applied": capture.decide(session, _proposal(session, pid), accept=True)}


@app.post("/inbox/{pid}/reject")
def reject(pid: uuid.UUID, session: Session = Depends(get_session)) -> dict:
    capture.decide(session, _proposal(session, pid), accept=False)
    return {"rejected": str(pid)}


# ---------- recall ----------

class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


@app.post("/ask")
async def ask(req: AskRequest, provider: ModelProvider = Depends(get_provider),
              session: Session = Depends(get_session)) -> dict:
    if not recall.retrieve(session, req.question):
        return {"answer": recall.NO_ANSWER, "sources": []}  # no model needed to say "I don't know"
    if not await provider.health():
        raise HTTPException(503, MODEL_DOWN)
    try:
        return await recall.answer(provider, session, req.question)
    except ModelProviderError as exc:
        raise HTTPException(502, str(exc)) from exc


# ---------- his documents (ADR 039) ----------

class Passphrase(BaseModel):
    passphrase: str = Field(min_length=1, max_length=200)


class VaultField(BaseModel):
    field: str = Field(min_length=1, max_length=60)
    value: str = Field(min_length=1, max_length=200)
    document: str = Field(default="", max_length=40)


class LoginEntry(BaseModel):
    site: str = Field(min_length=1, max_length=100)
    username: str = Field(default="", max_length=200)
    password: str = Field(min_length=1, max_length=500)
    notes: str = Field(default="", max_length=500)


class PersonEntry(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    relationship: str = Field(default="", max_length=200)
    organization: str = Field(default="", max_length=200)
    notes: str = Field(default="", max_length=2000)


@app.exception_handler(vault.VaultError)
async def vault_problem(_: Request, exc: vault.VaultError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=423 if isinstance(exc, vault.Locked) else 422)


@app.post("/vault/open", dependencies=[Depends(_from_our_page)])
def open_vault(body: Passphrase, request: Request) -> dict:
    client = f"vault:{request.client.host if request.client else 'unknown'}"
    if auth.locked_out(client):
        raise HTTPException(429, f"Too many attempts. Wait {auth.LOCKOUT_MINUTES} minutes.")
    try:
        vault.vault.open(body.passphrase)
    except vault.VaultError as exc:
        if "wrong" in str(exc):
            auth.record_failure(client)
        raise
    return {"documents": vault.vault.list()}


@app.post("/vault/lock")
def lock_vault() -> dict:
    vault.vault.lock()
    return {"ok": True}


@app.get("/vault")
def documents() -> dict:
    is_open = vault.vault.is_open()
    return {"exists": vault.vault.exists(), "open": is_open, "documents": vault.vault.list() if is_open else []}


@app.post("/vault/documents", dependencies=[Depends(_from_our_page)])
async def add_document(request: Request, name: str) -> dict:
    if int(request.headers.get("content-length") or 0) > vault.MAX_FILE:
        raise HTTPException(413, "The file is larger than 25 MB.")
    return await asyncio.to_thread(vault.vault.add, name, await request.body(), unquote(request.headers.get("x-pdf-password", "")))


@app.post("/vault/fields", dependencies=[Depends(_from_our_page)])
def add_field(body: VaultField) -> dict:
    return vault.vault.set_field(body.field, body.value, body.document)


@app.get("/vault/documents/{key}")
def get_document(key: str) -> Response:
    name, data = vault.vault.file(key)
    return Response(data, media_type="application/octet-stream", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}", "Cache-Control": "no-store"})


@app.delete("/vault/documents/{key}", dependencies=[Depends(_from_our_page)])
def remove_document(key: str) -> dict:
    vault.vault.remove(key)
    return {"documents": vault.vault.list()}


@app.get("/vault/logins")
def list_logins() -> dict:
    return {"open": vault.vault.is_open(), "logins": vault.vault.logins() if vault.vault.is_open() else []}


@app.post("/vault/logins", dependencies=[Depends(_from_our_page)])
def add_login(body: LoginEntry) -> dict:
    vault.vault.add_login(body.site, body.username, body.password, body.notes)
    return {"logins": vault.vault.logins()}


@app.post("/vault/logins/{key}/reveal", dependencies=[Depends(_from_our_page)])
def reveal_login(key: str) -> dict:
    """The real password, for his own screen. It never passes through a model or a log."""
    return vault.vault.reveal_login(key)


@app.delete("/vault/logins/{key}", dependencies=[Depends(_from_our_page)])
def remove_login(key: str) -> dict:
    vault.vault.remove_login(key)
    return {"logins": vault.vault.logins()}


# ---------- the phone (ADR 040) ----------

@app.get("/phone", include_in_schema=False)
def phone_page() -> FileResponse:
    return FileResponse(ROOT / "ui" / "phone.html", headers={"Cache-Control": "no-cache"})


@app.get("/phone/trust.crt", include_in_schema=False)
def phone_trust() -> FileResponse:
    """The certificate the phone must trust once (ops/scripts/phone_door.py). It is public: it has no key in it."""
    path = Path(os.environ.get("TRAVO_HOME", Path.home() / ".local/share/travo")) / "phone" / "authority.crt"
    if not path.is_file():
        raise HTTPException(404, "Run ops/travo phone first.")
    return FileResponse(path, media_type="application/x-x509-ca-cert", filename="travo.crt")


@app.get("/phone/{name}", include_in_schema=False)
def phone_file(name: str) -> FileResponse:
    kinds = {"sw.js": "text/javascript", "app.webmanifest": "application/manifest+json", "icon.svg": "image/svg+xml", "icon.png": "image/png"}
    if name not in kinds:
        raise HTTPException(404)
    return FileResponse(ROOT / "ui" / "phone" / name, media_type=kinds[name],
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/phone"})  # it lives in /phone/, and also keeps /phone


@app.get("/phone/map/{name}", include_in_schema=False)
def phone_map_asset(name: str) -> FileResponse:
    """Vendored map library (Leaflet), so the map works with no internet once it is cached."""
    kinds = {"leaflet.js": "text/javascript", "leaflet.css": "text/css",
             "marker-icon.png": "image/png", "marker-icon-2x.png": "image/png", "marker-shadow.png": "image/png"}
    if name not in kinds:
        raise HTTPException(404)
    return FileResponse(ROOT / "ui" / "phone" / "map" / name, media_type=kinds[name],
                        headers={"Cache-Control": "public, max-age=31536000"})


@app.get("/phone/tiles/{z}/{x}/{y}.png", include_in_schema=False)
async def map_tile(z: int, x: int, y: int) -> Response:
    """Map tiles from OpenStreetMap, cached on disk here. The phone caches them again, so a saved trip's area
    shows with no internet. Free, no key, no account (ADR 049)."""
    if not (0 <= z <= 19 and 0 <= x < 2**z and 0 <= y < 2**z):
        raise HTTPException(404)
    cached = Path(get_settings().data_dir) / "tiles" / str(z) / str(x) / f"{y}.png"
    if not cached.is_file():
        cached.parent.mkdir(parents=True, exist_ok=True)
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                r = await client.get(f"https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                                     headers={"User-Agent": "TRAVO/1.0 (personal maps)"})
                r.raise_for_status()
                cached.write_bytes(r.content)
        except httpx.HTTPError as exc:
            raise HTTPException(502, "map tile could not be fetched") from exc
    return FileResponse(cached, media_type="image/png", headers={"Cache-Control": "public, max-age=31536000"})


@app.get("/for-phone")
def for_phone() -> list[dict]:
    """What the laptop wants the phone to open. Handed over once; a tap there opens it, because phones do not let a page open apps by itself."""
    waiting = list(app.state.for_phone)
    app.state.for_phone.clear()
    return waiting


@app.get("/trip")
async def make_trip(place: str = "", km: float = 10, start: str = "") -> dict:
    """The pack the phone keeps for places without internet. No place: the last one made."""
    if not place.strip():
        path = get_settings().data_dir / "trips" / "latest.json"
        if not path.is_file():
            raise HTTPException(404, "No trip was prepared yet.")
        return json.loads(path.read_text(encoding="utf-8"))
    try:
        return await travel.pack(place.strip()[:200], max(1.0, min(30.0, km)), start.strip()[:200])
    except travel.TravelError as exc:
        raise HTTPException(422, str(exc)) from exc


# ---------- lists ----------

@app.get("/tasks")
def tasks(include_done: bool = False, session: Session = Depends(get_session)) -> list[dict]:
    stmt = select(Task).where(Task.deleted_at.is_(None))
    if not include_done:
        stmt = stmt.where(Task.status.in_(("todo", "doing")))
    projects = {p.id: p.name for p in session.scalars(select(Project))}
    people = {p.id: p.name for p in session.scalars(select(Person))}
    rows = session.scalars(stmt.order_by(Task.due.is_(None), Task.due, Task.priority))
    return [{"id": str(t.id), "title": t.title, "status": t.status, "priority": t.priority,
             "due": t.due.isoformat() if t.due else None, "overdue": bool(t.due and t.due < date.today()),
             "project": projects.get(t.project_id), "person": people.get(t.person_id), "notes": t.notes}
            for t in rows]


@app.get("/projects")
def projects(session: Session = Depends(get_session)) -> list[dict]:
    rows = session.scalars(select(Project).where(Project.deleted_at.is_(None)).order_by(Project.name))
    return [{"id": str(p.id), "name": p.name, "status": p.status, "area": p.area, "purpose": p.purpose} for p in rows]


def _person_json(p) -> dict:
    return {"id": str(p.id), "name": p.name, "relationship": p.relationship or "", "organization": p.organization or "", "notes": p.notes or ""}


@app.get("/people")
def people(session: Session = Depends(get_session)) -> list[dict]:
    rows = session.scalars(select(Person).where(Person.deleted_at.is_(None)).order_by(Person.name))
    return [_person_json(p) for p in rows]


@app.post("/people")
def add_person(body: PersonEntry, session: Session = Depends(get_session)) -> dict:
    fields = {k: (v or None) for k, v in body.model_dump().items() if k != "name"}
    p = writes.create(session, Person(name=body.name.strip(), source=capture.source_tag(), **fields), actor="owner")
    session.commit()
    return _person_json(p)


@app.patch("/people/{pid}")
def patch_person(pid: uuid.UUID, body: PersonEntry, session: Session = Depends(get_session)) -> dict:
    p = session.get(Person, pid)
    if not p or p.deleted_at:
        raise HTTPException(404, "No such person")
    writes.update(session, p, {"name": body.name.strip(), **{k: (v or None) for k, v in body.model_dump().items() if k != "name"}}, actor="owner", source=capture.source_tag())
    session.commit()
    return _person_json(p)


@app.delete("/people/{pid}")
def delete_person(pid: uuid.UUID, session: Session = Depends(get_session)) -> dict:
    p = session.get(Person, pid)
    if not p or p.deleted_at:
        raise HTTPException(404, "No such person")
    writes.update(session, p, {"deleted_at": datetime.now(timezone.utc)}, actor="owner", source=capture.source_tag())
    session.commit()
    return {"ok": True}


class TaskPatch(BaseModel):
    status: Literal["todo", "doing", "done", "dropped"]


@app.patch("/tasks/{tid}")
def patch_task(tid: uuid.UUID, body: TaskPatch, session: Session = Depends(get_session)) -> dict:
    t = session.get(Task, tid)
    if not t or t.deleted_at:
        raise HTTPException(404, "No such task")
    writes.update(session, t, {"status": body.status}, actor="owner", source=capture.source_tag())
    session.commit()
    return {"id": str(t.id), "status": t.status}


# ---------- training examples (reviewed by the owner, never automatic) ----------

class TrainingExample(BaseModel):
    messages: list[ChatTurn] = Field(min_length=2, max_length=20)
    edited: bool = False


@app.post("/training/examples")
def save_training_example(body: TrainingExample) -> dict:
    try:
        total = training.save([m.model_dump() for m in body.messages], edited=body.edited)
    except training.ExampleError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"saved": True, "total": total}


@app.get("/training/stats")
def training_stats() -> dict:
    return {"examples": training.count()}


# ---------- voice (ADR 022) ----------

@app.post("/voice/transcribe")
async def voice_transcribe(request: Request) -> dict:
    audio = await request.body()
    try:
        text = await asyncio.to_thread(voice.transcribe, audio)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"text": text}


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


@app.post("/voice/speak")
async def voice_speak(body: SpeakRequest) -> Response:
    try:
        audio, mime = await asyncio.to_thread(voice.synthesize, body.text)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return Response(content=audio, media_type=mime)


# ---------- extras kept out of the public repository ----------
# A module api/private.py, if there is one, may add its own routes and answer some chat messages itself.
answers_first: list[Callable[[str, ModelProvider, Callable[[], str], bool], StreamingResponse | None]] = []
if importlib.util.find_spec("api.private"):
    importlib.import_module("api.private").add_to(app, answers_first)
