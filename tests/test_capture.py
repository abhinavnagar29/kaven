from datetime import date

import pytest
from sqlalchemy import select

from core import capture
from memory.schema.models import Change, Memory, Person, Project, Proposal, Task

TODAY = date(2026, 12, 20)  # a Sunday


async def test_high_confidence_items_are_written_with_audit_log(session, provider):
    provider.queue({"reply": "Filed.", "items": [
        {"kind": "task", "title": "Send AtlasBench results to Prof. Sharman", "due": "2026-12-24",
         "project": "AtlasBench", "person": "Prof. Sharman", "priority": 1, "confidence": 0.95},
        {"kind": "memory", "title": "Prefers weekly progress emails on Friday", "confidence": 0.9},
    ]})
    proposal = await capture.propose(provider, "send results to sharman by thursday", [], today=TODAY)
    result = capture.file_proposal(session, proposal, "note", "chat:test")

    assert [a["kind"] for a in result["applied"]] == ["task", "memory"]
    task = session.scalar(select(Task))
    assert task.due == date(2026, 12, 24) and task.priority == 1
    assert session.scalar(select(Project)).name == "AtlasBench"
    assert session.scalar(select(Person)).name == "Prof. Sharman"
    assert session.scalar(select(Memory)).status == "confirmed"
    # project + person + task + memory, each logged once
    assert sorted(c.table_name for c in session.scalars(select(Change))) == ["memories", "people", "projects", "tasks"]


async def test_prompt_contains_today_and_known_projects_and_uses_schema(session, provider):
    provider.queue({"reply": "ok", "items": []})
    await capture.propose(provider, "x", ["AtlasBench", "Coursework"], today=TODAY)
    messages, params = provider.calls[0]
    assert "2026-12-20 (Sunday)" in messages[0].content
    assert "AtlasBench, Coursework" in messages[0].content
    assert params.json_schema["title"] == "CaptureProposal" and params.thinking is False


async def test_low_confidence_goes_to_inbox_and_can_be_confirmed(session, provider):
    provider.queue({"reply": "Not sure about this one.", "items": [
        {"kind": "task", "title": "Maybe book train to Kolkata", "confidence": 0.4}]})
    proposal = await capture.propose(provider, "maybe kolkata trip", [], today=TODAY)
    result = capture.file_proposal(session, proposal, "maybe kolkata trip", "chat:test")
    assert result["applied"] == [] and len(result["inbox"]) == 1
    assert session.scalar(select(Task)) is None

    p = session.scalar(select(Proposal))
    capture.decide(session, p, accept=True)
    assert session.scalar(select(Task)).title == "Maybe book train to Kolkata"
    assert p.status == "applied"
    with pytest.raises(ValueError):
        capture.decide(session, p, accept=False)


async def test_rejected_proposal_writes_nothing(session, provider):
    provider.queue({"reply": "?", "items": [{"kind": "memory", "title": "Likes tea", "confidence": 0.3}]})
    capture.file_proposal(session, await capture.propose(provider, "tea?", [], today=TODAY), "tea?", "chat:test")
    capture.decide(session, session.scalar(select(Proposal)), accept=False)
    assert session.scalar(select(Memory)) is None


async def test_json_inside_code_fence_is_accepted(provider):
    provider.queue('Here you go:\n```json\n{"reply": "ok", "items": []}\n```')
    assert (await capture.propose(provider, "x", [], today=TODAY)).reply == "ok"


@pytest.mark.parametrize("bad", [
    "not json at all",
    '{"reply": "ok", "items": [{"kind": "task", "title": "x", "due": "2026-02-30", "confidence": 0.9}]}',
    '{"reply": "ok", "items": [{"kind": "email", "title": "send it", "confidence": 0.9}]}',
    '{"reply": "ok", "items": [{"kind": "task", "title": "x", "confidence": 1.7}]}',
])
async def test_invalid_model_output_is_rejected(provider, bad):
    provider.queue(bad)
    with pytest.raises(capture.CaptureError):
        await capture.propose(provider, "x", [], today=TODAY)


async def test_existing_project_is_reused_case_insensitively(session, provider):
    for _ in range(2):
        provider.queue({"reply": "ok", "items": [{"kind": "task", "title": "t", "project": "atlasbench", "confidence": 0.9}]})
    session.add(Project(name="AtlasBench", source="seed"))
    session.commit()
    for _ in range(2):
        capture.file_proposal(session, await capture.propose(provider, "t", ["AtlasBench"], today=TODAY), "t", "chat:test")
    assert len(session.scalars(select(Project)).all()) == 1


def _proposal(*items, reply="Filed."):
    return capture.CaptureProposal(reply=reply, items=[capture.CaptureItem(confidence=0.9, **i) for i in items])


def test_repair_rolls_a_yearless_past_date_into_next_year():
    p = _proposal({"kind": "task", "title": "Pay hostel fees", "due": "2026-01-05"})
    assert capture._repair(p, "Pay hostel fees by 5 January", [], TODAY).items[0].due == "2027-01-05"


def test_repair_keeps_a_past_date_when_the_note_gives_the_year():
    p = _proposal({"kind": "task", "title": "Log expenses", "due": "2026-01-05"})
    assert capture._repair(p, "Log expenses from 5 January 2026", [], TODAY).items[0].due == "2026-01-05"


def test_repair_links_an_item_that_names_a_known_project_and_only_that_item():
    p = _proposal({"kind": "task", "title": "Run the Hindi subset of atlasbench"}, {"kind": "task", "title": "Buy ink"},
                  {"kind": "project", "title": "AtlasBench"})
    out = capture._repair(p, "Run the Hindi subset of atlasbench and buy ink", ["AtlasBench", "Coursework"], TODAY)
    assert [i.kind for i in out.items] == ["task", "task"]  # the repeated known project is dropped
    assert out.items[0].project == "AtlasBench" and out.items[1].project is None


def test_repair_replaces_a_reply_that_echoes_the_note():
    note = "Pay hostel fees by 5 January"
    p = _proposal({"kind": "task", "title": "Pay hostel fees", "due": "2027-01-05"}, reply=note)
    assert capture._repair(p, note, [], TODAY).reply == "Filed 1 item."


def test_repair_links_tasks_to_a_project_created_by_the_same_note():
    p = _proposal({"kind": "project", "title": "AtlasBench"}, {"kind": "task", "title": "Send the AtlasBench Hindi results"})
    out = capture._repair(p, "Starting AtlasBench. Send the AtlasBench Hindi results by Thursday", [], TODAY)
    assert out.items[1].project == "AtlasBench"
