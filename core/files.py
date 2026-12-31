"""His files, for the agent (ADR 035): find, read, open, convert, edit and tidy up, on Windows and Linux.

Finding, reading, opening and converting need no click: they change nothing that exists (a conversion makes
a new file). Editing, moving, copying and deleting do, and he sees exactly what will change. An edited file
is backed up first, "delete" means the trash, and nothing is ever overwritten.
"""
from __future__ import annotations

import difflib
import html
import os
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from core.config import get_settings
from core.search import distance

WINDOWS = os.name == "nt"
SKIP = {"node_modules", "__pycache__", "venv", "site-packages", "snap", "windows", "program files", "program files (x86)", "programdata",
        "$recycle.bin", "system volume information", "appdata", "browser-profiles", "pgdata", "proc", "sys"}
SECRET = re.compile(r"^\.env|\.(pem|key|p12|pfx|kdbx)$|^id_(rsa|ed25519|ecdsa)|credential|^\.(ssh|gnupg|aws)$|^shadow$", re.IGNORECASE)
FILLER = {"file", "files", "the", "a", "my", "find", "named", "called", "document", "open", "with", "of", "for", "and", "in", "from"}

IMAGES = {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tiff", "tif"}
AUDIO, VIDEO = {"mp3", "wav", "m4a", "ogg", "flac", "opus"}, {"mp4", "mkv", "webm", "avi", "mov"}
WRITING, SHEETS, SLIDES = {"docx", "doc", "odt", "rtf", "txt", "html"}, {"xlsx", "xls", "ods", "csv"}, {"pptx", "ppt", "odp"}
PLAIN = {"txt", "md", "csv", "json", "py", "c", "h", "cpp", "hpp", "java", "js", "ts", "tsx", "jsx", "html", "css", "sh", "ps1", "sql", "yml",
         "yaml", "toml", "ini", "cfg", "conf", "xml", "tex", "log", "rst", "go", "rs", "srt"}
OPENABLE = IMAGES | AUDIO | VIDEO | WRITING | SHEETS | SLIDES | {"pdf", "md", "epub", "svg"}  # never a program or script
PROJECT_MARKS = (".git", "package.json", "pyproject.toml", "requirements.txt", "CMakeLists.txt", "Makefile", "Cargo.toml", "go.mod", "README.md")
MAX_READ, WALK_SECONDS, KEEP_SECONDS, SHOWN = 12_000, 25, 300, 12
KINDS = {"photo": IMAGES, "photos": IMAGES, "image": IMAGES, "picture": IMAGES, "video": VIDEO, "movie": VIDEO, "song": AUDIO, "music": AUDIO, "audio": AUDIO,
         "word": {"docx", "doc", "odt"}, "excel": SHEETS, "spreadsheet": SHEETS, "powerpoint": SLIDES, "slides": SLIDES, "presentation": SLIDES,
         "resume": set(), **{e: {e} for e in OPENABLE | PLAIN - {"c", "h", "go", "log"}}}
KINDS |= {e: {e} for e in ("zip", "rar", "7z", "gz", "exe", "deb", "iso", "ipynb")}
KINDS["jpg"] = KINDS["jpeg"] = {"jpg", "jpeg"}
del KINDS["resume"]


def roots() -> list[Path]:
    """His own folder and his other drives. Not the system's."""
    home, others = Path.home(), []
    if WINDOWS:
        others = [Path(f"{d}:\\") for d in "DEFGH" if Path(f"{d}:\\").exists()]
    else:
        for base in ("/mnt", "/media/" + home.name):
            others += [p for p in Path(base).glob("*") if p.is_dir()] if Path(base).is_dir() else []
        # the Windows half of a dual-boot laptop: only the people's folders
        others = [p / "Users" if (p / "Windows").is_dir() and (p / "Users").is_dir() else p for p in others]
    return [home, *others]


def extension(path: Path) -> str:
    return path.suffix.lower().lstrip(".")


_listing: dict[tuple, tuple[float, list[tuple[str, str]], bool]] = {}


def _wanted(name: str) -> bool:
    return not name.startswith(".") and name.lower() not in SKIP


def _tops(root: Path) -> list[tuple[str, bool]]:
    """Split a drive into its first folders, so that they can be read at the same time. (folder, go deeper)"""
    try:
        return [(str(root), False), *((e.path, True) for e in os.scandir(root) if e.is_dir(follow_symlinks=False) and _wanted(e.name))]
    except OSError:
        return []


def _walk(top: tuple[str, bool], end: float) -> tuple[list[tuple[str, str]], bool]:
    found = []
    for folder, names, files in os.walk(top[0]):
        names[:] = [n for n in names if _wanted(n)]
        found += [(folder, name) for name in files if not name.startswith((".", "~$"))]
        found += [(folder, name + "/") for name in names]
        if not top[1]:
            names.clear()
        if time.monotonic() > end:
            return found, False
    return found, True


class Files:
    """One per job: it remembers what it found, so the model can say "#2" instead of copying a long path."""

    def __init__(self, places: list[Path] | None = None) -> None:
        self._places, self.found = places, []

    # ---------- finding ----------

    def _all(self) -> list[tuple[str, str]]:
        """Every (folder, name) worth finding. Drives are read side by side, and the list is kept for a few minutes."""
        places = tuple(self._places or roots())
        when, listed, whole = _listing.get(places, (0, [], True))
        if time.monotonic() - when > KEEP_SECONDS or not when:
            end = time.monotonic() + WALK_SECONDS
            with ThreadPoolExecutor() as pool:
                parts = list(pool.map(lambda top: _walk(top, end), [t for root in places for t in _tops(root)]))
            listed, whole = [f for files, _ in parts for f in files], all(done for _, done in parts)
            _listing[places] = time.monotonic(), listed, whole
        self.cut_short = not whole
        return listed

    def find(self, query: str) -> str:
        words = re.findall(r"[a-z0-9]+", query.lower())
        folders = bool({"folder", "folders", "directory", "project", "repo", "repository"} & set(words))
        kinds = set().union(*(KINDS[w] for w in words if w in KINDS))
        words = [w for w in words if w not in ("folder", "folders", "directory", "project", "repo", "repository")]
        words = [w for w in words if w not in FILLER and w not in KINDS] or [w for w in words if w not in FILLER and not kinds]
        if not words and not kinds:
            raise ValueError("say part of the file's name, or its type")
        close = []
        for folder, name in self._all():
            if name.endswith("/") != folders:
                continue
            if kinds and name.rsplit(".", 1)[-1].lower() not in kinds or SECRET.search(name):
                continue
            low, parent = name.lower(), os.path.basename(folder).lower()
            pieces = set(re.findall(r"[a-z]+|[0-9]+", low))
            score = 0.0
            for w in words:
                if w in pieces:
                    score += 3
                elif w in low:
                    score += 2
                elif w in parent and not folders:
                    score += 1
                elif len(w) > 4 and any(abs(len(p) - len(w)) < 3 and distance(w, p, 2 if len(w) > 6 else 1) <= (2 if len(w) > 6 else 1) for p in pieces if len(p) > 3):
                    score += 1.5  # he types fast
            if score or not words:
                close.append((score, folder, name))
        best = max((c[0] for c in close), default=0)
        rows = []
        for score, folder, name in close:
            if score >= best * 0.6:
                try:
                    info = os.stat(os.path.join(folder, name))
                except OSError:
                    continue
                path = Path(folder) / name
                if folders and (any((path / m).exists() for m in PROJECT_MARKS) or any(path.glob("*-main"))):
                    score += 2  # he means the folder with the code, not one that happens to have the name
                rows.append((score, info.st_mtime, info.st_size, path))
        rows.sort(key=lambda r: (-r[0], -r[1]))
        self.found = [r[3] for r in rows[:SHOWN]]
        if not rows:
            return "no file found" + (" in the time I had: name a folder" if self.cut_short else "")
        lines = [f"#{n} {path}  ({'folder' if path.is_dir() else size_text(size)}, changed {datetime.fromtimestamp(when):%d %b %Y})" for n, (_, when, size, path) in enumerate(rows[:SHOWN], 1)]
        more = len(rows) - SHOWN
        return "\n".join(lines) + (f"\nand {more} more: add a word to narrow it down" if more > 0 else "")

    def path(self, name: str, must_exist: bool = True) -> Path:
        name = name.strip().strip("\"'")
        if match := re.match(r"#(\d+)", name):
            if not 0 < int(match[1]) <= len(self.found):
                raise ValueError(f"{name} is not in the last find_file result")
            path = self.found[int(match[1]) - 1]
        else:
            path = Path(name).expanduser()
        if not path.is_absolute():
            path = Path(get_settings().data_dir).resolve() / "workspace" / path
        path = path.resolve()
        if any(SECRET.search(part) for part in path.parts):
            raise ValueError("that file holds passwords or keys: I leave those alone")
        if must_exist and not path.exists():
            raise ValueError(f"there is no {path}. Use find_file first, then its number, like #1")
        return path

    def _his(self, path: Path) -> Path:
        if not any(path.is_relative_to(r.resolve()) for r in [*(self._places or roots()), Path(get_settings().data_dir)]):
            raise ValueError(f"{path} belongs to the system, not to him: I do not change those")
        return path

    # ---------- reading and opening ----------

    def read(self, name: str) -> str:
        path = self.path(name)
        if path.is_dir():
            return "\n".join(sorted(p.name + ("/" if p.is_dir() else "") for p in path.iterdir() if not p.name.startswith("."))[:200]) or "(empty folder)"
        text = to_text(path)
        cut = f"\n[... {len(text) - MAX_READ} more characters]" if len(text) > MAX_READ else ""
        return (text[:MAX_READ] + cut).strip() or "(no text in this file)"

    def open(self, name: str) -> str:
        path = self.path(name)
        if not path.is_dir() and extension(path) not in OPENABLE:
            raise ValueError(f"I only open documents, pictures, audio, video and folders, not .{extension(path)} files: those could be programs")
        if WINDOWS:
            os.startfile(path)  # noqa: S606 - a document, checked above
        else:
            subprocess.Popen(["xdg-open", str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return f"opened {path}"

    # ---------- converting ----------

    def convert(self, name: str, to: str) -> str:
        path, to = self.path(name), re.sub(r"[^a-z0-9]", "", to.lower().split()[-1] if to.strip() else "")
        have = extension(path)
        if to == have:
            raise ValueError(f"it is already a .{to} file")
        make = converter(have, to)
        if make is None:
            raise ValueError(f"I cannot turn .{have} into .{to}. From .{have} I can make: {', '.join(targets(have)) or 'nothing'}")
        folder = path.parent if os.access(path.parent, os.W_OK) else self.path("x", must_exist=False).parent
        with tempfile.TemporaryDirectory(prefix="travo-convert-") as temporary:
            made = make(path, to, Path(temporary))
            if not made:
                raise ValueError("the converter made no file: the original may be damaged or protected")
            saved = []
            for n, new in enumerate(made, 1):
                target = free_name(folder / f"{path.stem}{f'-{n}' if len(made) > 1 else ''}.{to}")
                shutil.move(new, target)
                saved.append(target)
        self.found = saved[:SHOWN]
        _listing.clear()
        return f"made {saved[0]} ({size_text(saved[0].stat().st_size)})" + (f" and {len(saved) - 1} more, one for each page" if len(saved) > 1 else "")

    # ---------- changing, each after a click ----------

    def plan_edit(self, name: str, change: str) -> tuple[str, bytes, Path]:
        """What the edit would do, as a diff for him to read, and the new contents."""
        path = self._his(self.path(name))
        old, line, new = change.partition("\n=====\n") if "\n=====\n" in change else change.partition("=====")
        old, new = old.strip("\n"), new.strip("\n")
        if not line or not old:
            raise ValueError("content must be: the text as it is now, a line with only =====, the text it should become")
        kind = extension(path)
        if kind == "docx":
            before, after = to_text(path), None
            data = edit_docx(path, old, new)
            after = docx_text(data)
        elif kind in PLAIN or kind == "":
            raw = path.read_bytes()
            before = raw.decode("utf-8")
            lines = "\r\n" if "\r\n" in before else "\n"
            before = before.replace("\r\n", "\n")
            if (n := before.count(old)) != 1:
                raise ValueError(f"that text appears {n} times in {path.name}; it must appear exactly once. Copy it exactly with read_any")
            after = before.replace(old, new)
            data = after.replace("\n", lines).encode()
        else:
            raise ValueError(f"I can edit text files and .docx, not .{kind}. Convert it first")
        diff = "\n".join(list(difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=1))[2:])
        return f"Edit {path}:\n{diff[:3000]}", data, path

    def edit(self, data: bytes, path: Path) -> str:
        backup = Path(get_settings().data_dir).resolve() / "file-backups" / f"{datetime.now():%Y%m%d-%H%M%S}-{path.name}"
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup)
        path.write_bytes(data)
        return f"saved {path}. The old version is in {backup}"

    def plan_move(self, action: str, name: str, to: str) -> tuple[str, Path, Path]:
        path = self._his(self.path(name))
        if not to.strip():
            raise ValueError("content must say where to: a folder, or a new name")
        new = path.parent / to.strip() if not re.search(r"[/\\]", to) and not to.strip().startswith("~") else self.path(to, must_exist=False)
        if new.is_dir():
            new /= path.name
        new = self._his(new.resolve())
        if new.exists():
            raise ValueError(f"{new} already exists: I never overwrite. Choose another name")
        return f"{'Copy' if action == 'copy_file' else 'Move'} {path}\nto {new}", path, new

    def move(self, action: str, path: Path, new: Path) -> str:
        new.parent.mkdir(parents=True, exist_ok=True)
        if action == "copy_file":
            shutil.copytree(path, new) if path.is_dir() else shutil.copy2(path, new)
        else:
            shutil.move(path, new)
        self.found = [new]
        _listing.clear()
        return f"{'copied' if action == 'copy_file' else 'moved'} to {new}"

    def plan_trash(self, name: str) -> tuple[str, Path]:
        path = self._his(self.path(name))
        if path in [r.resolve() for r in roots()]:
            raise ValueError("that is a whole drive or home folder: no")
        inside = f" (a folder with {sum(len(f) for _, _, f in os.walk(path))} files in it)" if path.is_dir() else ""
        return f"Move to the trash: {path}{inside}", path

    def trash(self, path: Path) -> str:
        if WINDOWS:
            kind = "Directory" if path.is_dir() else "File"
            script = (f"Add-Type -AssemblyName Microsoft.VisualBasic; [Microsoft.VisualBasic.FileIO.FileSystem]::Delete{kind}"
                      "($env:TRAVO_TRASH, 'OnlyErrorDialogs', 'SendToRecycleBin')")
            done = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, env=os.environ | {"TRAVO_TRASH": str(path)})
        else:
            done = subprocess.run(["gio", "trash", str(path)], capture_output=True, text=True)
        if done.returncode or path.exists():
            raise ValueError(f"the trash refused it, so nothing was deleted: {done.stderr.strip()[:200]}")
        _listing.clear()
        return f"{path.name} is in the trash; it can be restored from there"


# ---------- file formats ----------

def size_text(size: int) -> str:
    for unit in ("bytes", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def free_name(path: Path) -> Path:
    n, wanted = 1, path
    while path.exists():
        path = wanted.with_stem(f"{wanted.stem} ({n})")
        n += 1
    return path


def _run(command: list[str], timeout: int = 180) -> None:
    done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=timeout,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode:
        raise ValueError(f"{Path(command[0]).name} failed: {(done.stderr or done.stdout).strip()[-300:]}")


def _tool(name: str) -> str:
    places = {"soffice": [r"C:\Program Files\LibreOffice\program\soffice.exe"]}
    path = shutil.which(name) or next((p for p in places.get(name, []) if Path(p).is_file()), None)
    if path:
        return path
    package = {"soffice": ("libreoffice", "TheDocumentFoundation.LibreOffice"), "ffmpeg": ("ffmpeg", "Gyan.FFmpeg"),
               "pdftotext": ("poppler-utils", "oschwartz10612.Poppler"), "pdftoppm": ("poppler-utils", "oschwartz10612.Poppler")}[name]
    raise ValueError(f"this needs {name}. Install it with: " + (f"winget install {package[1]}" if WINDOWS else f"sudo apt install {package[0]}"))


def _office(path: Path, to: str, out: Path) -> list[Path]:
    with tempfile.TemporaryDirectory(prefix="travo-office-") as profile:  # its own profile, or it fails while LibreOffice is open
        extra = ["--infilter=writer_pdf_import"] if extension(path) == "pdf" else []
        _run([_tool("soffice"), f"-env:UserInstallation={Path(profile).as_uri()}", "--headless", *extra, "--convert-to", to, "--outdir", str(out), str(path)])
    return list(out.iterdir())


def _media(path: Path, to: str, out: Path) -> list[Path]:
    options = ["-frames:v", "1", "-update", "1"] if to in IMAGES - {"gif"} else ["-vn"] if to in AUDIO else ["-vf", "fps=10,scale=480:-1"] if to == "gif" and extension(path) in VIDEO else []
    _run([_tool("ffmpeg"), "-loglevel", "error", "-i", str(path), *options, str(out / f"out.{to}")], 1800)
    return list(out.iterdir())


def _pdf_text(path: Path, to: str, out: Path) -> list[Path]:
    _run([_tool("pdftotext"), "-layout", str(path), str(out / "out.txt")])
    return list(out.iterdir())


def _pdf_pages(path: Path, to: str, out: Path) -> list[Path]:
    _run([_tool("pdftoppm"), "-r", "150", "-png" if to == "png" else "-jpeg", str(path), str(out / "page")])
    return sorted(out.iterdir())


def converter(have: str, to: str):
    if have == "pdf":
        return _pdf_text if to == "txt" else _pdf_pages if to in ("png", "jpg", "jpeg") else _office if to in ("docx", "odt") else None
    if have in IMAGES:
        return _office if to == "pdf" else _media if to in IMAGES else None
    if have in VIDEO:
        return _media if to in VIDEO | AUDIO | {"gif"} else None
    if have in AUDIO:
        return _media if to in AUDIO else None
    for group in (WRITING | {"md"}, SHEETS, SLIDES):
        if have in group and (to == "pdf" or to in group - {"md"}):
            return _office
    return None


def targets(have: str) -> list[str]:
    return sorted(t for t in OPENABLE if t != have and converter(have, t))


def docx_text(data: bytes) -> str:
    import io
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        xml = z.read("word/document.xml").decode()
    return "\n".join(html.unescape("".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", p))) for p in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S))


def to_text(path: Path) -> str:
    kind = extension(path)
    if kind == "docx":
        return docx_text(path.read_bytes())
    if kind == "pdf" or kind in (WRITING | SHEETS | SLIDES) - PLAIN:
        with tempfile.TemporaryDirectory(prefix="travo-read-") as folder:
            if kind in SLIDES:  # LibreOffice has no text export for slides
                path = _office(path, "pdf", Path(folder))[0]
                kind = "pdf"
            made = _pdf_text(path, "txt", Path(tempfile.mkdtemp(dir=folder))) if kind == "pdf" else _office(path, "csv" if kind in SHEETS else "txt:Text (encoded):UTF8", Path(folder))
            return made[0].read_text(encoding="utf-8", errors="replace")
    data = path.read_bytes()[: MAX_READ * 8]
    if b"\0" in data[:4000]:
        raise ValueError(f"{path.name} is not text. I can read documents, PDFs, sheets, slides and text files")
    return data.decode("utf-8", errors="replace")


def edit_docx(path: Path, old: str, new: str) -> bytes:
    """Word cuts a sentence into pieces at random. The change goes into the first piece it touches, which keeps
    that piece's style, and everything else in the file stays byte for byte the same."""
    import io
    source = path.read_bytes()
    with zipfile.ZipFile(io.BytesIO(source)) as z:
        entries = [(i, z.read(i)) for i in z.infolist()]
    xml = next(d for i, d in entries if i.filename == "word/document.xml").decode()
    piece = re.compile(r"(<w:t(?: [^>]*)?>)([^<]*)(</w:t>)")
    changed = 0

    def paragraph(match: re.Match) -> str:
        nonlocal changed
        parts = list(piece.finditer(match[0]))
        texts = [html.unescape(p[2]) for p in parts]
        whole = "".join(texts)
        if old not in whole:
            return match[0]
        changed += whole.count(old)
        start = whole.index(old)
        end, at, put, result = start + len(old), 0, False, []
        for text in texts:
            left, right = max(start, at), min(end, at + len(text))
            if left < right:
                text = text[: left - at] + ("" if put else new) + text[right - at:]
                put = True
            at += len(texts[len(result)])
            result.append(text)
        pieces = iter(result)
        return piece.sub(lambda p: f'<w:t xml:space="preserve">{html.escape(next(pieces), quote=False)}</w:t>', match[0])

    xml = re.sub(r"<w:p[ >].*?</w:p>", paragraph, xml, flags=re.S)
    if changed != 1:
        raise ValueError(f"that text appears {changed} times in one paragraph of {path.name}; it must appear exactly once")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info, data in entries:
            z.writestr(info, xml.encode() if info.filename == "word/document.xml" else data)
    return out.getvalue()
