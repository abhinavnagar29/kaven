"""Explain code from the code itself (ADR 038): one file, or a whole project, with the exact lines.

A project does not fit in a small model's memory. So the code is cut into its functions and classes, the
pieces that matter for the question are found by search, and the model explains those, next to a map of
everything else. Every "file:line" in its answer is then checked: one that was not shown to it is removed.
"""
from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass
from pathlib import Path

from brain.providers import GenerationParams, Message, ModelProvider
from core import project
from core.files import SECRET
from core.search import Index

CODE = {".py", ".c", ".h", ".cpp", ".hpp", ".cc", ".java", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".rb", ".php", ".cs", ".kt", ".swift", ".sql", ".sh", ".ps1", ".mjs", ".cjs"}
SHOWN = 14_000  # characters of code, about half of what the model can hold
LONGEST_PIECE = 90  # lines
STARTS = re.compile(r"^(?:export |default |public |private |protected |static |async |abstract |final |inline |virtual |extern |pub |template.*> ?)*"
                    r"(?:function|class|struct|enum|interface|type|fn|func|impl|trait|def|namespace|CREATE TABLE|const \w+ = (?:async )?(?:\(|function)|[\w:<>*&,\s]+?[\s*&]~?[\w:]+\([^;]*\)\s*(?:const\s*)?\{?\s*$)")
INSTRUCTIONS = """You are TRAVO, explaining code to the owner, a computer science student who will have to explain it to
others himself. Use only the code below; if it does not show something, say so. Never guess what unseen code does.
{wanted}
Point to the code as file:line, copied from the numbers in the left margin. Plain words, short paragraphs, no filler."""
WHOLE = """Answer in this order:
1. What it does, in two sentences.
2. How it works, step by step in the order it runs, from the entry point, with file:line for each step.
3. The two or three ideas in it that matter most, and why they are done this way.
4. One question an interviewer would ask about it, with a good short answer."""


@dataclass(frozen=True)
class Piece:
    file: str
    first: int
    last: int
    name: str
    text: str


def _python_pieces(file: str, text: str) -> list[Piece]:
    lines, pieces, at = text.splitlines(), [], 1

    def add(first: int, last: int, name: str) -> None:
        if last >= first and any(x.strip() for x in lines[first - 1:last]):
            pieces.append(Piece(file, first, last, name, "\n".join(lines[first - 1:last])))

    for node in ast.parse(text).body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
        add(at, first - 1, "")
        if isinstance(node, ast.ClassDef) and node.end_lineno - first > LONGEST_PIECE:
            inner = first
            for part in (n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
                start = min([part.lineno, *(d.lineno for d in part.decorator_list)])
                add(inner, start - 1, f"class {node.name}")
                add(start, part.end_lineno, f"{node.name}.{part.name}")
                inner = part.end_lineno + 1
            add(inner, node.end_lineno, f"class {node.name}")
        else:
            add(first, node.end_lineno, ("class " if isinstance(node, ast.ClassDef) else "") + node.name)
        at = node.end_lineno + 1
    add(at, len(lines), "")
    return pieces


def pieces(file: str, text: str) -> list[Piece]:
    if file.endswith(".py"):
        try:
            return _python_pieces(file, text)
        except SyntaxError:
            pass
    lines = text.splitlines()
    starts = [n for n, line in enumerate(lines, 1) if line[:1] not in (" ", "\t", "}", "#", "/", "*", "") and STARTS.match(line)]
    cuts, out = sorted({1, *starts}), []
    for first, after in zip(cuts, [*cuts[1:], len(lines) + 1]):
        for start in range(first, after, LONGEST_PIECE):
            last = min(after, start + LONGEST_PIECE) - 1
            body = "\n".join(lines[start - 1:last])
            if body.strip():
                words = re.search(r"~?[\w:]+(?=\s*\()|(?<=class |truct )\w+|(?<=\s)\w+(?=\s*[={:])", lines[start - 1])
                out.append(Piece(file, start, last, words[0] if words and start in starts else "", body))
    return out


def sources(folder: Path) -> list[Path]:
    found = []
    for root, names, files in os.walk(folder):
        names[:] = sorted(n for n in names if n not in project.SKIP - {"tests", "test"} and not n.startswith("."))
        found += [Path(root) / f for f in sorted(files) if Path(f).suffix in CODE and not SECRET.search(f) and ".min." not in f]
    return [p for p in found if p.stat().st_size < 400_000][:600]


def outline(all_pieces: list[Piece], limit: int = 3500) -> str:
    """Each file with the names defined in it: the map of the project."""
    by_file: dict[str, list[str]] = {}
    for p in all_pieces:
        by_file.setdefault(p.file, [])
        if p.name and p.name not in by_file[p.file]:
            by_file[p.file].append(p.name)
    text = "\n".join(f"{f}: {', '.join(names[:14])}{' ...' if len(names) > 14 else ''}" for f, names in by_file.items())
    return text if len(text) <= limit else text[:limit].rsplit("\n", 1)[0] + "\n(more files not listed)"


def choose(all_pieces: list[Piece], question: str, entry: str) -> list[Piece]:
    """The pieces to show: the ones the question is about; without a question, where the program starts and what that uses."""
    index = Index(f"{p.file} {p.name} {re.sub(r'([a-z])([A-Z])', r'\1 \2', p.name).replace('_', ' ')} {p.text}" for p in all_pieces)
    order: list[int] = []
    tests = re.compile(r"(^|/)(_*test|spec|bench|example|script)", re.I)
    if question:  # tests talk about everything, so they count for less than the code that does it
        found = index.search(question, 60)
        order = [n for n, _ in sorted(found, key=lambda f: -f[1] * (0.4 if tests.search(all_pieces[f[0]].file) and "test" not in question.lower() else 1))]
    else:
        starting = [n for n, p in enumerate(all_pieces) if not tests.search(p.file) and
                    (p.name in ("main", "app", "create_app") or (entry and entry in p.file) or re.search(r'^if __name__|FastAPI\(|Flask\(|express\(\)|^int main', p.text, re.M))]
        order = starting[:8]
        called = " ".join(re.findall(r"\b(\w{4,})\s*\(", " ".join(all_pieces[n].text for n in order)))
        named = {p.name.split(".")[-1].split("::")[-1]: n for n, p in enumerate(all_pieces) if p.name and not tests.search(p.file)}
        order += [named[c] for c in dict.fromkeys(called.split()) if c in named]
        order += sorted((n for n, p in enumerate(all_pieces) if not tests.search(p.file)), key=lambda n: -len(all_pieces[n].text))
    chosen, size = [], 0
    for n in dict.fromkeys(order):
        if size + len(all_pieces[n].text) * 1.15 <= SHOWN:
            chosen.append(all_pieces[n])
            size += len(all_pieces[n].text) * 1.15
    return sorted(chosen, key=lambda p: (p.file, p.first))


def show(chosen: list[Piece]) -> str:
    out, file = [], ""
    for p in chosen:
        if p.file != file:
            out.append(f"\n=== {p.file}")
            file = p.file
        out += [f"{n:4} {line}" for n, line in enumerate(p.text.splitlines(), p.first)]
    return "\n".join(out)


def check_lines(answer: str, chosen: list[Piece]) -> str:
    """Remove references to lines the model was not shown: it cannot know what is there."""
    def seen(match: re.Match) -> str:
        first, last = int(match[2]), int(match[3] or match[2])
        ok = any((p.file == match[1] or p.file.endswith("/" + match[1])) and p.first <= first and last <= p.last + 1 for p in chosen)
        joined = any((p.file == match[1] or p.file.endswith("/" + match[1])) and p.first <= first <= p.last for p in chosen) and \
            any((p.file == match[1] or p.file.endswith("/" + match[1])) and p.first <= last <= p.last for p in chosen)
        return match[0] if ok or joined else match[1]
    return re.sub(r"([\w./-]+\.\w{1,4}):(\d+)(?:[-–](\d+))?", seen, answer)


async def explain(provider: ModelProvider, path: Path, question: str = "") -> str:
    if path.is_dir():
        files = sources(path)
        if not files:
            raise ValueError(f"there is no source code in {path}")
        found = [x for f in files for x in pieces(f.relative_to(path).as_posix(), f.read_text(encoding="utf-8", errors="replace"))]
        parts = project.parts(path)
        entry = next(iter(re.findall(r"[\w/]+(?=[:.]\w+ )|\S+\.(?:py|js)\b", parts[0].start)), "").replace(".", "/") if parts else ""
        about = f"The project {path.name}.\nAll its files, and what each defines:\n{outline(found)}\n\nThe parts that matter here:"
    else:
        if path.suffix not in CODE:
            raise ValueError(f"{path.name} is not source code. read_any shows its text")
        found, entry, about = pieces(path.name, path.read_text(encoding="utf-8", errors="replace")), "", f"The file {path.name}:"
    whole = sum(len(p.text) for p in found) * 1.15 <= SHOWN
    chosen = found if whole else choose(found, question.strip(), entry)
    if not chosen:
        raise ValueError("nothing in the code matches that question. Ask with a word that is in the code")
    wanted = f"His question: {question.strip()}\nAnswer it directly first, then show how the code does it." if question.strip() else WHOLE
    out = await provider.generate([Message("system", INSTRUCTIONS.format(wanted=wanted)), Message("user", f"{about}\n{show(chosen)}")],
                                  GenerationParams(temperature=0.2, max_tokens=1200))
    return check_lines(out.text.strip(), chosen)
