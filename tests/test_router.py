import json

import pytest

from brain import router
from core.config import get_settings


@pytest.fixture(autouse=True)
def _clear_settings_cache(monkeypatch):
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.parametrize("question,expected", [
    ("Debug this stack trace for me", "coding_hard"),
    ("Write me a function to parse CSV", "coding_hard"),
    ("What's the latest CVE for OpenSSL?", "current_info"),
    ("What's the current price of this GPU?", "current_info"),
    ("Search for the best laptop under 60k", "current_info"),
    ("Google this for me: Qwen3.5 release date", "current_info"),
    ("Can you look up the AtlasBench paper online", "current_info"),
    ("Research this topic for me: LoRA fine-tuning", "current_info"),
    ("Who won the match yesterday", "current_info"),
    ("How do I harden my home network?", "security_deep"),
    ("What's due this week?", "general"),
    ("Who is Kabir?", "general"),
])
def test_classify(question, expected):
    assert router.classify(question) == expected


def test_personal_questions_never_escalate_even_if_worded_like_a_hard_category(monkeypatch):
    monkeypatch.setenv("TRAVO_ALLOW_ESCALATION", "true")
    monkeypatch.setenv("TRAVO_ANTHROPIC_API_KEY", "sk-ant-test")
    decision = router.decide("Can you debug my morning routine", is_about_user=True)
    assert decision.escalate is False
    assert decision.category == "personal_fact"


def test_general_questions_stay_local():
    decision = router.decide("What's due this week?", is_about_user=False)
    assert decision.escalate is False
    assert decision.category == "general"
    assert decision.provider is None


def test_hard_category_does_not_escalate_when_disabled(monkeypatch):
    monkeypatch.setenv("TRAVO_ALLOW_ESCALATION", "false")
    decision = router.decide("Debug this segfault", is_about_user=False)
    assert decision.escalate is False
    assert "disabled" in decision.reason


def test_hard_category_does_not_escalate_without_a_key(monkeypatch):
    monkeypatch.setenv("TRAVO_ALLOW_ESCALATION", "true")
    monkeypatch.setenv("TRAVO_ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("TRAVO_DEEPSEEK_API_KEY", "")
    decision = router.decide("Debug this segfault", is_about_user=False)
    assert decision.escalate is False
    assert "no API key" in decision.reason


def test_hard_category_escalates_once_allowed_and_keyed(monkeypatch):
    monkeypatch.setenv("TRAVO_ALLOW_ESCALATION", "true")
    monkeypatch.setenv("TRAVO_DEEPSEEK_API_KEY", "sk-test")
    decision = router.decide("Debug this segfault", is_about_user=False)
    assert decision.escalate is True
    assert decision.provider == "deepseek"
    assert decision.category == "coding_hard"


def test_escalation_is_logged(tmp_path, monkeypatch):
    monkeypatch.setenv("TRAVO_DATA_DIR", str(tmp_path))
    decision = router.RouteDecision(True, "coding_hard", "anthropic", "test reason")
    router.log_escalation("Debug this", decision, answered=True)
    lines = (tmp_path / "logs" / "escalations.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["question"] == "Debug this"
    assert row["provider"] == "anthropic"
    assert row["answered"] is True


@pytest.mark.parametrize("question,personal", [
    ("What medicine does the owner take currently?", True),
    ("What is the latest on my thesis?", True),
    ("search for flights, I leave Friday", True),
    ("tell me my current GATE rank", True),
    ("search for laptops for me", False),
    ("Write me a function to parse CSV", False),
    ("who won the match yesterday", False),
])
def test_is_personal(question, personal):
    assert router.is_personal(question) is personal


@pytest.mark.parametrize("text,expected", [
    ("Open my email and check for new messages", True),
    ("Click the submit button on that form", True),
    ("Run this command for me", True),
    ("Run some code to check this", True),
    ("Download that file and install it", True),
    ("Check my wifi and firewall status", True),
    ("List my open windows", True),
    ("Write me a script and run it", True),
    ("What's due this week?", False),
    ("Who is Kabir?", False),
    ("How does Prof. Sharman like updates?", False),
    ("Explain how LoRA fine-tuning works", False),
])
def test_needs_agent(text, expected):
    assert router.needs_agent(text) is expected


@pytest.mark.parametrize("text,agent", [
    ("How do I install vlc?", False), ("what does this command run?", False), ("explain how to open a website in python", False),
    ("Can you install vlc?", True), ("open example.com and click the link", True), ("download the file and then open it", True)])
def test_a_question_about_doing_something_is_not_a_job(text, agent):
    assert router.needs_agent(text) is agent
