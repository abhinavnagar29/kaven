"""Stand-in for llama-server, for developing the UI and API without a GPU or model.

It speaks the same HTTP API (/health, /v1/chat/completions with and without streaming) but
contains NO model: capture requests get a simple rule-based JSON proposal, recall requests get
an answer quoting the first record, and chat echoes. Never use it to judge answer quality.

    uv run python ops/scripts/stub_model_server.py        # listens on 127.0.0.1:8080
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, timedelta

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI(title="TRAVO stub model server")
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def resolve_due(text: str, today: date) -> str | None:
    t = text.lower()
    if "tomorrow" in t:
        return (today + timedelta(days=1)).isoformat()
    if "today" in t:
        return today.isoformat()
    for i, d in enumerate(DAYS):
        if d in t:
            ahead = (i - today.weekday()) % 7 or 7
            return (today + timedelta(days=ahead)).isoformat()
    m = re.search(r"\b(20\d\d-\d\d-\d\d)\b", t)
    return m.group(1) if m else None


def capture_reply(system: str, note: str) -> dict:
    m = re.search(r"Today is (\d{4}-\d\d-\d\d)", system)
    today = date.fromisoformat(m.group(1)) if m else date.today()
    known = re.search(r"Known projects: (.*?)\. Use", system)
    projects = [p.strip() for p in known.group(1).split(",")] if known and known.group(1) != "none yet" else []
    project = next((p for p in projects if p.lower() in note.lower()), None)
    items = []
    for part in re.split(r"\band\b|;|\n", note):
        part = part.strip(" .,")
        if len(part) < 4:
            continue
        low = part.lower()
        if low.startswith(("i prefer", "i like", "remember")):
            items.append({"kind": "memory", "title": part, "confidence": 0.9})
        elif "maybe" in low:
            items.append({"kind": "task", "title": part, "confidence": 0.5, "due": resolve_due(part, today)})
        else:
            items.append({"kind": "task", "title": part[:1].upper() + part[1:], "due": resolve_due(part, today),
                          "project": project, "priority": 1 if "urgent" in low else 3, "confidence": 0.9})
    return {"reply": f"Filed {len(items)} item(s). (stub model)", "items": items}


def answer_for(messages: list[dict], params: dict) -> str:
    system = next((m["content"] for m in messages if m["role"] == "system"), "")
    user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
    if params.get("response_format", {}).get("type") == "json_schema":
        return json.dumps(capture_reply(system, user))
    if "Records:" in system:
        first = re.search(r"\[([TPHM]\d+)\] (.+)", system)
        return f"From your records: {first.group(2)} [{first.group(1)}]. (stub model)" if first else "I don't have that stored."
    return f"(stub model) You said: {user}"


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/v1/chat/completions")
async def completions(request: Request):
    body = await request.json()
    text = answer_for(body["messages"], body)
    if not body.get("stream"):
        return JSONResponse({"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                             "usage": {"prompt_tokens": 0, "completion_tokens": len(text.split())}})

    def gen():
        for word in re.findall(r"\S+\s*", text):
            yield "data: " + json.dumps({"choices": [{"delta": {"content": word}}]}) + "\n\n"
            time.sleep(0.02)
        yield "data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8080, log_level="warning")
