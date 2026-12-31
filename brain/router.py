"""Escalation router (ADR 013).

TRAVO answers locally by default: fast, free, private, and grounded in the owner's own records.
For a narrow set of categories the local 4B model is known to be weak at -- hard coding
problems, anything needing current/live information, deep security guidance beyond what's in
the owner's own stored notes -- it asks an external frontier model instead of guessing, so it
says "let me check" instead of hallucinating.

Personal facts never escalate, whatever the category looks like: a question about the owner
himself stays local and grounded in his own profile/records, full stop. Escalation is off
unless TRAVO_ALLOW_ESCALATION=true in .env AND a key is configured for the chosen provider.
Every escalation is appended to TRAVO_DATA_DIR/logs/escalations.jsonl so nothing that left the
machine is silent.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from core.config import get_settings

Category = str  # "personal_fact" | "coding_hard" | "current_info" | "security_deep" | "general"

# Categories the local model is routed away from by default, regardless of how confident it sounds.
ALWAYS_ESCALATE = {"coding_hard", "current_info", "security_deep"}

# Which provider handles which category, in preference order; the first with a configured key wins.
CATEGORY_PROVIDERS: dict[str, tuple[str, ...]] = {
    "coding_hard": ("groq", "anthropic", "deepseek"),
    "current_info": ("groq", "anthropic", "deepseek"),
    "security_deep": ("groq", "anthropic", "deepseek"),
}

_CODING_WORDS = re.compile(
    r"\b(debug(ging)?|refactor|algorithm|complexity|architecture|design pattern|stack ?trace|"
    r"traceback|compil(e|ing)|segfault|race condition|concurrency|optimi[sz]e|big-?o|"
    r"write (a |me )?(a )?(function|script|program|class)|fix this (code|bug|error))\b",
    re.IGNORECASE,
)
_CURRENT_WORDS = re.compile(
    r"\b(latest|current|today'?s|this week'?s|right now|breaking news|price of|stock price|"
    r"newest release|version of|released|cve-?\d*|vulnerability in|patch for|as of (today|now)|"
    r"search( the web| online)? for|google (it|this|that)\b|look (it |this |that )?up( online)?|"
    r"research (this|that|it)|find (out |me )?(information|info|articles|news) (on|about)|"
    r"what'?s happening with|who won|what happened)\b",
    re.IGNORECASE,
)
_SECURITY_WORDS = re.compile(
    r"\b(harden(ing)?|firewall|exploit|vulnerability|encryption|zero-?day|malware|ransomware|"
    r"pentest|penetration test|network security|attack surface|threat model)\b",
    re.IGNORECASE,
)


# "search for laptops for me" is a request, not a question about him; "my", "I" and his name still count as personal.
_REQUEST_IDIOMS = re.compile(r"\b(for|tell|give|show|write|find|help|teach|get) me\b", re.IGNORECASE)
_PERSONAL_WORDS = re.compile(r"\b(i|me|my|mine|myself|owner)\b", re.IGNORECASE)


def is_personal(question: str) -> bool:
    return bool(_PERSONAL_WORDS.search(_REQUEST_IDIOMS.sub(" ", question)))


def classify(question: str) -> Category:
    """Cheap, deterministic category guess -- no model call, so it costs nothing to run on every question."""
    if _CURRENT_WORDS.search(question):
        return "current_info"
    if _CODING_WORDS.search(question):
        return "coding_hard"
    if _SECURITY_WORDS.search(question):
        return "security_deep"
    return "general"


@dataclass(frozen=True)
class RouteDecision:
    escalate: bool
    category: Category
    provider: str | None  # the first choice
    reason: str
    providers: tuple[str, ...] = ()  # every configured choice, in order: the gateway falls through them


def decide(question: str, is_about_user: bool) -> RouteDecision:
    if is_about_user:
        # Personal facts never leave the machine, whatever the category looks like.
        return RouteDecision(False, "personal_fact", None, "about the owner; stays local")
    category = classify(question)
    if category not in ALWAYS_ESCALATE:
        return RouteDecision(False, category, None, "local model handles this category")
    settings = get_settings()
    if not settings.allow_escalation:
        return RouteDecision(False, category, None, "escalation disabled (TRAVO_ALLOW_ESCALATION not set)")
    providers = tuple(p for p in CATEGORY_PROVIDERS[category] if settings.escalation_key(p))
    if not providers:
        return RouteDecision(False, category, None, f"no API key configured for '{category}'")
    return RouteDecision(True, category, providers[0], f"category '{category}' routed to {providers[0]}", providers)


_AGENT_WORDS = re.compile(
    r"\b(open|click|browse|navigate|uninstall|explain (my |the |this )?[\w. /-]{1,40}(code|project|file|repo|function)|explain \S+\.(py|c|cpp|js|ts|java|go|rs)|run (my |the |this )?[\w-]+( project| app| server| repo)?$|(run|start|stop|set ?up) (my |the |this )?.{1,40}(project|repo|server|app)|change (the |my )?(settings?|wallpaper|theme|volume|brightness|time ?zone)|(turn|switch) (on|off)|set (the |my )?(volume|brightness|wallpaper|time ?zone|screen)|"
    r"(increase|decrease|raise|lower|mute|unmute)\b.{0,12}\b(volume|brightness|sound|screen)|convert|my \w+ (is not|isn.?t|not|stopped) working|debug (this|my) (computer|laptop|system|pc)|"
    r"find (the |my |a )?[\w .-]{1,40}(file|pdf|photo|document|resume|video)|go to a? ?(website|page|url)|download|install|terminal|"
    r"run\b[\w' ]{0,25}\b(this|that|the|a|some|my)?\b[\w' ]{0,10}\b(command|code|script)|"
    r"execute|automate|fill (in|out)|log ?in to|submit|"
    r"check (my )?(wi-?fi|network|firewall|disk|battery|ram)|list (my )?(windows|open) ?(windows|apps)?|"
    r"find (and )?(click|open|download)|write (a |me )?(a )?(file|script|program) and (save|run)|"
    r"save (it |this )?(to|as) a file|complete my task|do (this|that) for me|step by step|and then)\b",
    re.IGNORECASE,
)


# Things he asks to have done to this computer or to his files, in the ways he says them.
_DO_WORDS = re.compile(
    r"\b(slow|hang(s|ing)?|frozen|freez\w+|overheat\w*)\b.*\b(fix|laptop|computer|pc|system)\b|\b(fix|repair|debug|solve)\b.*\b(laptop|computer|pc|system|project|error|bug|code|program|app|it)\b|"
    r"\bno (sound|audio|internet|network|display|wi-?fi)\b|\b(delete|remove|move|rename|copy|sort|clean|organi[sz]e|zip|unzip|extract|compress|back ?up)\b.*\b(files?|folders?|pdfs?|photos?|images?|videos?|downloads|documents|desktop|project|resume)\b|"
    r"\b(make|create)\b.*\b(folder|file|directory|document|note)\b|\b(edit|update|change|correct)\b.*\b(resume|cv|file|document|docx?|text file)\b|\bkill\b.*\b(process|port|program|app)\b|"
    r"\b(take a )?screenshot\b|\block (my |the )?(screen|laptop|computer)\b|\b(shut ?down|restart|reboot|suspend) (my |the |this )?(laptop|computer|pc|system)\b|\b(what is|what's|which program is) (using|eating|running)\b.*\b(disk|space|ram|memory|cpu|port|laptop|computer)\b",
    re.IGNORECASE)
_DO_MORE = re.compile(
    r"\b(remove|delete|get rid of)\b.*\bfrom (my |the |this )?(laptop|computer|pc|system)\b|\b(make|set|put) (the |my )?(volume|brightness|sound)\b|\b(rename|move|copy|delete|open|zip|unzip|edit) \S+\.\w{2,5}\b|"
    r"\b(wi-?fi|bluetooth|sound|audio|keyboard|touchpad|speakers?|microphone|camera|headphones?|internet|battery|screen|printer)\b.*\b(is not|isn.?t|not|stopped|won.?t|doesn.?t|no longer)\b.*\b(work\w*|connect\w*|charg\w*|turn\w*|detect\w*|show\w*)\b|"
    r"\bwhat(?: is|'?s) (eating|using|filling|slowing)\b|\bfind (a |the )?(photo|picture|scan|copy) of my\b", re.IGNORECASE)

# "How do I install vlc?" wants an answer, not an installation. "Can you install vlc?" does want one.
_QUESTION = re.compile(r"\s*(hey |ok |so )*(travo,? )?(how (do|does|can|could|should|would|to)\b|what\b|why\b|when\b|which\b|who\b|"
                       r"explain (?!.{0,50}(code|project|file|repo|function|\.(py|c|cpp|js|ts|java|go|rs))\b)|tell me (how|what|why)\b|(is|are|does) )", re.IGNORECASE)


def needs_agent(text: str) -> bool:
    """A rough, deterministic guess at whether a chat message is really a multi-step job (ADR 024): browsing,
    running something, touching files or settings, several steps chained together. Wrong sometimes in both
    directions, by design cheap (no model call) -- the Agent button is still there to force it either way."""
    return bool(_AGENT_WORDS.search(text) or _DO_WORDS.search(text)) and not _QUESTION.match(text) or bool(_DO_MORE.search(text)) and not re.match(r"\s*(how|why|explain)\b", text, re.I)


def log_escalation(question: str, decision: RouteDecision, answered: bool, kind: str = "llm",
                   provider: str | None = None) -> None:
    """Append-only audit trail for every escalation attempt, so nothing that left the machine is silent.

    kind: "llm" (asked an external model, brain/providers/external.py) or "search" (a live web
    search, brain/providers/search.py) -- both leave the machine, both get logged the same way.
    """
    path = Path(get_settings().data_dir) / "logs" / "escalations.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "when": datetime.now(timezone.utc).isoformat(),
        "kind": kind,
        "question": question,
        "category": decision.category,
        "provider": provider or decision.provider,
        "reason": decision.reason,
        "answered": answered,
    }
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
