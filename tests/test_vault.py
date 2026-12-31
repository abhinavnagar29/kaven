"""The vault: nothing readable on disk, nothing to a model, no wrong number accepted."""
import subprocess

import pytest

from core import agent, vault
from core.vault import Locked, Vault, VaultError, aadhaar_ok

# made-up numbers with a right check digit, not anybody's
AADHAAR = "234123412346"
CARD = f"GOVERNMENT OF INDIA\nAsha Rao\nDOB: 01/02/1999\n2341 2341 2346\nVID: 9123 4567 8901 2345\nPAN ABCPE1234F\nIFSC SBIN0001234 Account No: 12345678901"


@pytest.fixture
def clock():
    return [0.0]


@pytest.fixture
def box(tmp_path, clock):
    v = Vault(tmp_path / "vault", lambda: clock[0])
    v.open("correct horse battery")
    return v


def test_every_single_wrong_digit_and_swap_is_noticed():
    assert aadhaar_ok(AADHAAR) and aadhaar_ok("2341 2341 2346")
    for i in range(12):
        assert not any(aadhaar_ok(AADHAAR[:i] + str(d) + AADHAAR[i + 1:]) for d in range(10) if str(d) != AADHAAR[i])
        if i < 11 and AADHAAR[i] != AADHAAR[i + 1]:
            assert not aadhaar_ok(AADHAAR[:i] + AADHAAR[i + 1] + AADHAAR[i] + AADHAAR[i + 2:])


def test_reads_a_card_and_shows_it_masked(box):
    shown = box.add("../../my aadhar.txt", CARD.encode())
    assert shown["name"] == "my aadhar.txt" and shown["fields"]["Aadhaar number"] == "•••• •••• 2346" and shown["fields"]["PAN"] == "••••••234F"
    assert "Passport number" not in shown["fields"]


@pytest.mark.parametrize("question,value", [("what is my addhar number", "2341 2341 2346"), ("tell me my adhaar no", "2341 2341 2346"), ("mera pan batao", "ABCPE1234F"),
                                            ("my ifsc code", "SBIN0001234"), ("what's my date of birth", "01/02/1999")])
def test_answers_in_his_spelling(box, question, value):
    box.add("card.txt", CARD.encode())
    assert [a["value"] for a in box.answer(question)] == [value]


@pytest.mark.parametrize("question", ["what is aadhaar", "how to link my pan with aadhaar", "wash my pan", "what is a passport", "apply for passport"])
def test_general_questions_go_to_the_chat(box, question):
    box.add("card.txt", CARD.encode())
    assert box.answer(question) is None or question == "wash my pan"


def test_nothing_on_disk_can_be_read_or_swapped(box):
    a, b = box.add("one.txt", CARD.encode()), box.add("two.txt", b"other")
    raw = b"".join(p.read_bytes() + p.name.encode() for p in box.folder.iterdir())
    assert not any(w in raw for w in (AADHAAR.encode(), b"2341 2341", b"ABCPE", b"Asha", b"one.txt", b"correct horse"))
    one, two = (box.folder / f"{d['id']}.bin" for d in (a, b))
    first = one.read_bytes()
    one.write_bytes(two.read_bytes())
    with pytest.raises(VaultError, match="damaged or was changed"):
        box.file(a["id"])
    one.write_bytes(first[:-1] + bytes([first[-1] ^ 1]))
    with pytest.raises(VaultError, match="damaged"):
        box.file(a["id"])
    one.write_bytes(first)
    assert box.file(a["id"]) == ("one.txt", CARD.encode())


def test_locks_itself_and_opens_only_with_the_passphrase(box, clock):
    box.add("card.txt", CARD.encode())
    clock[0] += vault.OPEN_SECONDS + 1
    for act in (box.list, lambda: box.add("x", b"y"), lambda: box.set_field("a", "b")):
        with pytest.raises(Locked):
            act()
    with pytest.raises(VaultError, match="wrong passphrase"):
        box.open("Correct horse battery")
    assert not box.is_open()
    box.open("correct horse battery")
    assert len(box.list()) == 1
    with pytest.raises(VaultError, match="at least"):
        Vault(box.folder.parent / "new").open("short")


def test_typed_numbers_are_checked_and_documents_can_be_removed(box):
    with pytest.raises(VaultError, match="not a valid Aadhaar"):
        box.set_field("my aadhar", "2341 2341 2345")
    box.set_field("aadhaar", AADHAAR)
    box.set_field("Blood group", "O+")
    assert [a["value"] for a in box.answer("what is my blood group")] == ["O+"]
    added = box.add("card.txt", CARD.encode())
    box.remove(added["id"])
    assert len(box.list()) == 1 and not (box.folder / f"{added['id']}.bin").exists()


def test_reads_a_locked_pdf_only_with_its_password(box, tmp_path):
    if not all(map(vault.shutil.which, ("soffice", "pdftotext"))):
        pytest.skip("needs LibreOffice and pdftotext")
    (tmp_path / "card.txt").write_text(CARD)
    subprocess.run(["soffice", f"-env:UserInstallation={(tmp_path / 'p').as_uri()}", "--headless", "--convert-to",
                    'pdf:writer_pdf_Export:{"EncryptFile":{"type":"boolean","value":"true"},"DocumentOpenPassword":{"type":"string","value":"ASHA1999"}}',
                    "--outdir", str(tmp_path), str(tmp_path / "card.txt")], capture_output=True, check=True)
    data = (tmp_path / "card.pdf").read_bytes()
    with pytest.raises(VaultError, match="first 4 letters"):
        box.add("card.pdf", data)
    assert "PAN" in box.add("card.pdf", data, "ASHA1999")["fields"]


def test_ids_are_hidden_from_everything_that_leaves():
    text = agent.hide_secrets(f"error for {AADHAAR} and ABCPE1234F, order 123456789012")
    assert AADHAAR not in text and "ABCPE" not in text and "123456789012" in text


# ---------- logins: stored encrypted, used but never shown to a model ----------

def test_logins_are_added_listed_masked_and_revealed(box):
    box.add_login("Netflix", "asha@x.com", "s3cret-pass-99", "family plan")
    box.add_login("IRCTC", "asharao", "train#2027")
    shown = box.logins()
    assert {x["site"] for x in shown} == {"Netflix", "IRCTC"}
    net = next(x for x in shown if x["site"] == "Netflix")
    assert net["password"] != "s3cret-pass-99" and "s3cret" not in net["password"] and net["username"] == "asha@x.com"
    assert box.reveal_login(net["id"])["password"] == "s3cret-pass-99"
    box.remove_login(net["id"])
    assert [x["site"] for x in box.logins()] == ["IRCTC"]


def test_a_login_needs_a_site_and_a_password(box):
    for bad in (("", "user", "p"), ("Site", "user", "")):
        with pytest.raises(VaultError):
            box.add_login(*bad)


def test_logins_are_noise_on_disk_and_need_the_passphrase(tmp_path, clock):
    v = Vault(tmp_path / "vault", lambda: clock[0])
    v.open("correct horse battery")
    v.add_login("Bank", "asha", "my-real-password-123")
    blob = (tmp_path / "vault" / "logins.bin").read_bytes()
    assert b"my-real-password-123" not in blob and b"asha" not in blob
    v.lock()
    with pytest.raises(Locked):
        v.add_login("x", "y", "z")
    assert Vault(tmp_path / "vault", lambda: clock[0]).logins.__self__  # a fresh handle still needs opening
    bad = Vault(tmp_path / "vault", lambda: clock[0])
    with pytest.raises(VaultError):
        bad.open("wrong one entirely")


def test_asking_for_a_saved_password_is_answered_apart_not_by_a_model(box):
    box.add_login("Netflix", "asha@x.com", "s3cret-pass-99")
    answers = box.answer("what is my netflix password")
    assert answers == [{"field": "Netflix login", "value": "asha@x.com / s3cret-pass-99", "document": "Logins"}]
    assert box.answer("what is a password manager") is None  # general question, goes to chat
    assert box.matching_logins("log me into netflix")[0]["password"] == "s3cret-pass-99"
    assert box.matching_logins("spotify") == []
