"""His documents: Aadhaar, PAN, passport, marksheets (ADR 039).

Three rules, kept by the design and not by trust:
  - On disk everything is encrypted with a key made from a passphrase that is stored nowhere. Without it the
    files are noise, for a thief and for TRAVO alike.
  - No model ever sees what is in here. "What is my PAN?" is recognised by rules, looked up, and answered by
    this file. The answer is not added to the chat, so it cannot be sent, logged or learned from later.
  - Numbers with a check digit are checked, so a misread digit is refused and not remembered as fact.
"""
from __future__ import annotations

import base64
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from core.config import get_settings

OPEN_SECONDS = 600  # locks itself this long after the last use
MAX_FILE = 25_000_000
SHORTEST = 8


class VaultError(ValueError):
    pass


class Locked(VaultError):
    pass


# ---------- what is in a document ----------

_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6], [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
      [5, 9, 8, 7, 6, 0, 4, 3, 2, 1], [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2], [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
      [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1], [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def aadhaar_ok(number: str) -> bool:
    """The last digit of an Aadhaar number checks the others (Verhoeff). It catches every single wrong digit."""
    digits = re.sub(r"\D", "", number)
    if len(digits) != 12 or digits[0] in "01":
        return False
    check = 0
    for place, digit in enumerate(reversed(digits)):
        check = _D[check][_P[place % 8][int(digit)]]
    return check == 0


@dataclass(frozen=True)
class Kind:
    name: str
    asked: str  # how he may call it
    find: str  # where it stands in a document
    ok: object = None


KINDS = [
    Kind("Aadhaar number", r"\ba+d+h*a+r|uid(ai)?\b", r"(?<!\d)([2-9]\d{3}[ -]?\d{4}[ -]?\d{4})(?![ -]?\d)", aadhaar_ok),
    Kind("PAN", r"\bpan\b", r"\b([A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z])\b"),
    Kind("Passport number", r"passport", r"(?i:passport)[\s\S]{0,80}?\b([A-PR-WY][1-9]\d{6})\b"),
    Kind("Driving licence number", r"driv\w+|\bdl\b|licen[cs]e", r"\b([A-Z]{2}[- ]?\d{2}[- ]?(?:19|20)\d{2}[- ]?\d{7})\b"),
    Kind("Voter ID number", r"voter|epic\b|election", r"\b([A-Z]{3}\d{7})\b"),
    Kind("Bank account number", r"(bank )?acc(oun)?t (no|number|num)|bank account", r"(?i:a/?c|account)\s*(?i:no|number|num)?\.?\s*[:\-]?\s*(\d{9,18})\b"),
    Kind("IFSC code", r"ifsc", r"\b([A-Z]{4}0[A-Z0-9]{6})\b"),
    Kind("Roll number", r"roll\s*(no|num)", r"(?i:roll)\s*(?i:no|number|num)?\.?\s*[:\-]?\s*([A-Z0-9]{6,14})\b"),
    Kind("Vehicle number", r"(vehicle|car|bike|registration) (no|number|num)", r"\b([A-Z]{2}[ -]?\d{2}[ -]?[A-Z]{1,3}[ -]?\d{4})\b"),
    Kind("Date of birth", r"\bdob\b|date of birth|birth ?da(y|te)|born", r"(?i:dob|date of birth|birth)\D{0,30}(\d{1,2}[/.-]\d{1,2}[/.-]\d{4})"),
]


def read_fields(text: str) -> dict[str, str]:
    found = {}
    for kind in KINDS:
        for match in re.finditer(kind.find, text):
            if kind.ok is None or kind.ok(match[1]):
                value = match[1].strip()
                found[kind.name] = " ".join(re.findall(r"\d{4}", re.sub(r"\D", "", value))) if kind.name == "Aadhaar number" else value
                break
    return found


def masked(value: str) -> str:
    """Enough to recognise it, not enough to use it."""
    show = max(0, len(re.sub(r"\W", "", value)) - 4)
    out, seen = "", 0
    for c in value:
        out += c if not c.isalnum() or seen >= show else "•"
        seen += c.isalnum()
    return out


def text_of(name: str, data: bytes, password: str = "") -> str:
    """The text of a PDF, picture or text file. The plain file exists only in a private folder in memory, for a moment."""
    kind = Path(name).suffix.lower()
    memory = "/dev/shm" if os.path.isdir("/dev/shm") else None
    with tempfile.TemporaryDirectory(prefix="travo-vault-", dir=memory) as folder:
        path = Path(folder) / f"document{kind}"
        path.write_bytes(data)

        def run(*argv: str) -> str:
            done = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
            if done.returncode and b"password" in done.stderr.lower():
                raise VaultError("this PDF has its own password. For an e-Aadhaar it is the first 4 letters of your name in capitals and your year of birth")
            return done.stdout.decode(errors="replace")

        if kind == ".pdf":
            if not shutil.which("pdftotext"):
                raise VaultError("reading PDFs needs pdftotext: sudo apt install poppler-utils")
            text = run("pdftotext", "-layout", *(["-upw", password] if password else []), str(path), "-")
            if len(text.strip()) > 20 or not shutil.which("tesseract"):
                return text
            run("pdftoppm", "-r", "200", "-png", *(["-upw", password] if password else []), str(path), str(path.with_suffix("")))
            return "\n".join(run("tesseract", str(p), "-") for p in sorted(Path(folder).glob("*.png"))[:8])
        if kind in (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"):
            return run("tesseract", str(path), "-") if shutil.which("tesseract") else ""
        if kind in (".txt", ".md", ".csv"):
            return data.decode("utf-8", errors="replace")
        if kind == ".docx":
            from core.files import docx_text
            return docx_text(data)
    return ""


# ---------- the vault ----------

class Vault:
    def __init__(self, folder: Path | None = None, clock=time.monotonic) -> None:
        self._folder, self._clock = folder, clock
        self._key: bytes | None = None
        self._until = 0.0

    @property
    def folder(self) -> Path:
        return self._folder or Path(get_settings().data_dir).resolve() / "vault"

    @property
    def _index(self) -> Path:
        return self.folder / "index.bin"

    def exists(self) -> bool:
        return self._index.is_file()

    def is_open(self) -> bool:
        if self._key and self._clock() > self._until:
            self.lock()
        return self._key is not None

    def lock(self) -> None:
        self._key = None

    def _use(self) -> bytes:
        if not self.is_open():
            raise Locked("the vault is locked")
        self._until = self._clock() + OPEN_SECONDS
        return self._key  # type: ignore[return-value]

    @staticmethod
    def _make_key(passphrase: str, salt: bytes) -> bytes:
        return Scrypt(salt=salt, length=32, n=2**17, r=8, p=1).derive(passphrase.encode())  # slow on purpose: 128 MB for each guess

    def _write(self, path: Path, data: bytes, salt: bytes = b"") -> None:
        nonce, part = secrets.token_bytes(12), path.with_suffix(".part")
        # the file's own name is sealed in too, so encrypted files cannot be swapped with each other
        part.write_bytes(salt + nonce + AESGCM(self._use()).encrypt(nonce, data, path.name.encode()))
        os.replace(part, path)

    def _read(self, path: Path, skip: int = 0) -> bytes:
        raw = path.read_bytes()[skip:]
        try:
            return AESGCM(self._use()).decrypt(raw[:12], raw[12:], path.name.encode())
        except InvalidTag as exc:
            raise VaultError(f"{path.name} is damaged or was changed") from exc

    def open(self, passphrase: str) -> None:
        """The first passphrase ever given makes the vault."""
        if not self.exists():
            if len(passphrase) < SHORTEST:
                raise VaultError(f"use at least {SHORTEST} characters. Nobody can recover this passphrase, so write it down somewhere safe")
            self.folder.mkdir(parents=True, exist_ok=True)
            salt = secrets.token_bytes(16)
            self._key, self._until = self._make_key(passphrase, salt), self._clock() + OPEN_SECONDS
            self._write(self._index, b"[]", salt)
            return
        self._key, self._until = self._make_key(passphrase, self._index.read_bytes()[:16]), self._clock() + OPEN_SECONDS
        try:
            self._documents()
        except VaultError as exc:
            self.lock()
            raise VaultError("wrong passphrase") from exc

    def _documents(self) -> list[dict]:
        return json.loads(self._read(self._index, 16))

    def _save(self, documents: list[dict]) -> None:
        self._write(self._index, json.dumps(documents, ensure_ascii=False).encode(), self._index.read_bytes()[:16])

    def add(self, name: str, data: bytes, password: str = "") -> dict:
        self._use()
        if not data or len(data) > MAX_FILE:
            raise VaultError("the file is empty, or larger than 25 MB")
        name = re.sub(r"[^\w .()-]", "_", Path(name).name)[:100] or "document"
        fields = read_fields(text_of(name, data, password))
        document = {"id": secrets.token_hex(8), "name": name, "added": datetime.now(timezone.utc).isoformat(timespec="seconds"), "fields": fields}
        self._write(self.folder / f"{document['id']}.bin", data)
        self._save([*self._documents(), document])
        return self._shown(document)

    def set_field(self, field: str, value: str, document: str = "") -> dict:
        """Typed in by him: for a photo that could not be read, or a number that is on no document."""
        field, value = field.strip()[:60], value.strip()[:200]
        if not field or not value:
            raise VaultError("give a name and a value")
        if re.search(KINDS[0].asked, field, re.I):
            field = "Aadhaar number"
            if not aadhaar_ok(value):
                raise VaultError("that is not a valid Aadhaar number: a digit is wrong or missing")
        documents = self._documents()
        target = next((d for d in documents if d["id"] == document), None) or next((d for d in documents if d["name"] == "Typed by you"), None)
        if target is None:
            target = {"id": secrets.token_hex(8), "name": "Typed by you", "added": datetime.now(timezone.utc).isoformat(timespec="seconds"), "fields": {}}
            documents.append(target)
        target["fields"][field] = value
        self._save(documents)
        return self._shown(target)

    @staticmethod
    def _shown(document: dict) -> dict:
        return document | {"fields": {k: masked(v) for k, v in document["fields"].items()}}

    def list(self) -> list[dict]:
        return [self._shown(d) for d in self._documents()]

    def file(self, key: str) -> tuple[str, bytes]:
        document = next((d for d in self._documents() if d["id"] == key), None)
        if document is None or not (path := self.folder / f"{document['id']}.bin").is_file():
            raise VaultError("there is no such document")
        return document["name"], self._read(path)

    def remove(self, key: str) -> None:
        documents = self._documents()
        if not any(d["id"] == key for d in documents):
            raise VaultError("there is no such document")
        self._save([d for d in documents if d["id"] != key])
        (self.folder / f"{key}.bin").unlink(missing_ok=True)

    # ---------- logins: site, username, password, notes ----------

    @property
    def _logins_path(self) -> Path:
        return self.folder / "logins.bin"

    def _logins(self) -> list[dict]:
        if not self._logins_path.is_file():
            self._use()
            return []
        return json.loads(self._read(self._logins_path))

    def _save_logins(self, logins: list[dict]) -> None:
        self._write(self._logins_path, json.dumps(logins, ensure_ascii=False).encode())

    def add_login(self, site: str, username: str, password: str, notes: str = "") -> dict:
        self._use()
        site, username, notes = site.strip()[:100], username.strip()[:200], notes.strip()[:500]
        if not site or not password:
            raise VaultError("a login needs at least a site and a password")
        login = {"id": secrets.token_hex(8), "site": site, "username": username, "password": password[:500],
                 "notes": notes, "added": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        self._save_logins([*self._logins(), login])
        return self._shown_login(login)

    @staticmethod
    def _shown_login(login: dict) -> dict:
        return {k: (masked(v) if k == "password" else v) for k, v in login.items()}

    def logins(self) -> list[dict]:
        return [self._shown_login(x) for x in self._logins()]

    def reveal_login(self, key: str) -> dict:
        login = next((x for x in self._logins() if x["id"] == key), None)
        if login is None:
            raise VaultError("there is no such login")
        return login  # the real password, for his screen only

    def remove_login(self, key: str) -> None:
        logins = self._logins()
        if not any(x["id"] == key for x in logins):
            raise VaultError("there is no such login")
        self._save_logins([x for x in logins if x["id"] != key])

    def matching_logins(self, question: str) -> list[dict]:
        """The real logins he is asking for, by site name. Shown on his screen, never sent to a model."""
        words = [w for w in re.findall(r"[a-z0-9.]+", question.lower()) if len(w) > 2]
        return [x for x in self._logins() if any(w in x["site"].lower() for w in words)]

    def answer(self, question: str) -> list[dict] | None:
        """[{field, value, document}] for what he asks, [] if it is not here, None if this is not about his documents."""
        is_login = _LOGIN_ASK.search(question) and _MINE.search(question)
        wanted = asked_for(question, [f for d in self._documents() for f in d["fields"]] if self.is_open() else [])
        if wanted is None and not is_login:
            return None
        if not self.is_open():
            return []
        out = [{"field": f, "value": v, "document": d["name"]} for d in self._documents() for f, v in (wanted and d["fields"].items() or []) if f in wanted]
        for login in (self.matching_logins(question) if is_login else []):
            value = (f"{login['username']} / " if login["username"] else "") + login["password"]
            out.append({"field": f"{login['site']} login", "value": value, "document": "Logins"})
        return out


_MINE = re.compile(r"\b(my|mine|mera|meri|mere)\b", re.I)
_LOGIN_ASK = re.compile(r"\b(password|passwd|login|log ?in details?|credentials?|username|user ?id|pin for)\b", re.I)
_NOT_A_LOOKUP = re.compile(r"\b(what is (a|an|the)|how (to|do|can)|why|apply|link|update|change|lost|download|difference|explain|cook|fry\w*|pan cake|burn\w*|find|open|photo|picture|scan|copy|send|convert)\b", re.I)


def asked_for(question: str, own: list[str] = ()) -> set[str] | None:
    """Which stored facts a message asks for. Needs "my", so that questions about Aadhaar in general go to the chat."""
    if len(question) > 160 or not _MINE.search(question) or _NOT_A_LOOKUP.search(question):
        return None
    wanted = {k.name for k in KINDS if re.search(k.asked, question, re.I)}
    wanted |= {f for f in own if re.search(rf"\b{re.escape(f)}\b", question, re.I)}
    return wanted or None


def hide_ids(text: str) -> str:
    """For anything about to leave this machine or be written to a log."""
    text = re.sub(KINDS[0].find, lambda m: "[Aadhaar hidden]" if aadhaar_ok(m[1]) else m[0], text)
    for name in ("PAN", "Voter ID number"):
        kind = next(k for k in KINDS if k.name == name)
        text = re.sub(kind.find, f"[{name} hidden]", text)
    return text


def encode(data: bytes) -> str:
    return base64.b64encode(data).decode()


vault = Vault()
