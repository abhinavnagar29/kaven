from datetime import date

from core import recall
from memory.schema.models import Memory, Person, Project, Task

TODAY = date(2026, 12, 20)  # Sunday


def seed(session):
    p = Project(name="AtlasBench", purpose="Benchmark for reading maps with language models", source="seed")
    guide = Person(name="Prof. Sharman", relationship="thesis guide", source="seed")
    session.add_all([p, guide])
    session.flush()
    session.add_all([
        Task(title="Send evaluation results", due=date(2026, 12, 23), project_id=p.id, person_id=guide.id, source="seed"),
        Task(title="Pay hostel fees", due=date(2026, 12, 18), source="seed"),
        Task(title="Renew passport", due=date(2027, 3, 1), source="seed"),
        Task(title="Old finished thing", due=date(2026, 12, 21), status="done", source="seed"),
        Memory(content="Prof. Sharman prefers short progress updates by email", status="confirmed", source="seed"),
        Memory(content="Unconfirmed guess about tea", status="proposed", source="seed"),
    ])
    session.commit()


def test_due_this_week_includes_overdue_but_not_far_or_done(session):
    seed(session)
    texts = [r.text for r in recall.retrieve(session, "what's due this week?", TODAY)]
    assert any("Send evaluation results" in t for t in texts)
    assert any("Pay hostel fees" in t for t in texts)
    assert not any("passport" in t or "Old finished" in t for t in texts)


def test_keyword_retrieval_finds_project_person_and_confirmed_memory_only(session):
    seed(session)
    texts = " | ".join(r.text for r in recall.retrieve(session, "What does Sharman prefer?", TODAY))
    assert "prefers short progress updates" in texts
    assert "person: Prof. Sharman" in texts
    assert "tea" not in texts


def test_tasks_found_through_project_name(session):
    seed(session)
    texts = [r.text for r in recall.retrieve(session, "anything open on AtlasBench", TODAY)]
    assert any("Send evaluation results" in t for t in texts)


async def test_no_records_means_no_model_call(session, provider):
    seed(session)
    out = await recall.answer(provider, session, "What is my blood group?", TODAY, profile="")
    assert out == {"answer": recall.NO_ANSWER, "sources": []}
    assert provider.calls == []


async def test_question_about_him_uses_the_profile_even_with_no_records(session, provider):
    seed(session)
    provider.queue("Your hometown is Jaipur [ME].")
    out = await recall.answer(provider, session, "Where is my hometown?", TODAY, profile="Hometown: Jaipur.")
    assert out["answer"] == "Your hometown is Jaipur [ME]."
    assert "Hometown: Jaipur." in provider.calls[0][0][0].content


async def test_question_not_about_him_with_no_records_skips_the_model(session, provider):
    seed(session)
    out = await recall.answer(provider, session, "What is the capital of Peru?", TODAY, profile="Hometown: Jaipur.")
    assert out["answer"] == recall.NO_ANSWER and provider.calls == []


async def test_answer_marks_cited_sources(session, provider):
    seed(session)
    provider.queue("You need to send the evaluation results by Wednesday [T1].")
    out = await recall.answer(provider, session, "what's due this week", TODAY, profile="")
    cited = [s for s in out["sources"] if s["cited"]]
    assert len(cited) == 1 and cited[0]["ref"] == "T1"
    system = provider.calls[0][0][0].content
    assert "ONLY his profile and the records below" in system and "[T1]" in system


def test_typing_mistakes_and_other_word_forms_still_find_the_record(session):
    seed(session)
    for question, text in [("when do i renw my pasport", "Renew passport"), ("hostal fee", "Pay hostel fees"), ("evaluated result for Sharmn", "Send evaluation results")]:
        assert text in recall.retrieve(session, question, TODAY)[0].text, question


def test_the_best_match_comes_first_and_our_own_labels_do_not_match(session):
    seed(session)
    assert "passport" in recall.retrieve(session, "passport for the hostel", TODAY)[0].text or "hostel" in recall.retrieve(session, "passport for the hostel", TODAY)[0].text
    assert recall.retrieve(session, "what is my priority status", TODAY) == []


def test_keywords_drop_stopwords():
    assert recall.keywords("What did Prof. Sharman ask for last week?") == ["prof", "sharman", "ask", "last"]
