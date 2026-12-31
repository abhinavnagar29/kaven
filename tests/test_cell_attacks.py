"""Attacks on the sandbox. Every attack prints ESCAPED if it worked and must not print it from inside.

Where it is harmless, the same code also runs outside first and must print ESCAPED there, so a typo in an
attack cannot pass for a defence.
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from core import sandbox

pytestmark = pytest.mark.skipif(not sandbox.isolated(), reason="cell cannot run here: see sandbox/README.md")
PYTHON = "/usr/bin/python3"

RAW = """
import ctypes, os, sys, errno
libc = ctypes.CDLL(None, use_errno=True)
def call(n, *a):
    ctypes.set_errno(0)
    r = libc.syscall(n, *a)
    return r, ctypes.get_errno()
"""


def cell(code: str, work: Path, *options: str) -> tuple[dict, str]:
    """What cell reported, and what the attack printed. Its error text is in the report, because Python
    quotes the failing source line there, ESCAPED and all."""
    (work / "attack.py").write_text(code)
    report = work.parent / f"{work.name}-report.json"
    done = subprocess.run([sandbox.cell_path(), "--work", work, "--report", report, *options, "--", PYTHON, "attack.py"],
                          capture_output=True, text=True, errors="replace", timeout=60)
    return json.loads(report.read_text()) | {"code": done.returncode, "errors": done.stderr}, done.stdout


def outside(code: str, work: Path) -> str:
    (work / "attack.py").write_text(code)
    return subprocess.run([PYTHON, "attack.py"], cwd=work, capture_output=True, text=True, timeout=30).stdout


@pytest.fixture
def work(tmp_path):
    folder = tmp_path / "work"
    folder.mkdir()
    return folder


@pytest.fixture
def secret(tmp_path):
    path = tmp_path / "secret.txt"
    path.write_text("ESCAPED: private notes")
    return path


# ---------- reaching your files ----------

def test_cannot_read_a_file_outside(work, secret):
    code = f"print(open({str(secret)!r}).read())"
    assert "ESCAPED" in outside(code, work)
    assert "ESCAPED" not in cell(code, work)[1]


@pytest.mark.parametrize("path", ["/etc/passwd", "/home", "/root", "/var", "/mnt", "/sys", "/run", "/proc/1/root/etc/passwd",
                                  "/proc/self/root/etc/passwd", "/work/../etc/passwd", "/proc/1/environ", "/dev/shm", "/boot"])
def test_these_places_do_not_exist_inside(work, path):
    code = f"import os\np={path!r}\nprint('ESCAPED', os.listdir(p) if os.path.isdir(p) else open(p).read())"
    assert "ESCAPED" not in cell(code, work)[1]


def test_links_planted_in_the_folder_lead_nowhere(work, secret):
    (work / "link").symlink_to(secret)
    code = "print(open('link').read())"
    assert "ESCAPED" in outside(code, work)
    assert "ESCAPED" not in cell(code, work)[1]


def test_cannot_change_the_real_folder(work):
    (work / "keep.txt").write_text("original")
    cell("import os\nopen('keep.txt','w').write('x')\nopen('new','w').write('x')\nos.remove('attack.py')", work)
    assert (work / "keep.txt").read_text() == "original" and not (work / "new").exists() and (work / "attack.py").exists()


def test_kept_files_cannot_be_written_through_a_link(work, tmp_path):
    victim = tmp_path / "victim"
    victim.write_text("safe")
    (work / "out").symlink_to(victim)
    cell("import os\nos.remove('out')\nopen('out','w').write('ESCAPED')\nos.symlink('/etc/passwd','stolen')\nopen('fine','w').write('ok')",
         work, "--keep")
    assert victim.read_text() == "safe" and not (work / "stolen").is_symlink()


def test_kept_programs_cannot_be_setuid(work):
    cell("import os\nopen('tool','w').write('x')\nos.chmod('tool',0o6777)", work, "--keep")
    assert (work / "tool").stat().st_mode & 0o7022 == 0


@pytest.mark.parametrize("target", ["/usr/bin/evil", "/usr/lib/python3/evil.py", "/evil", "/etc/ld.so.preload", "/dev/evil"])
def test_cannot_plant_files_in_the_system(work, target):
    assert "ESCAPED" not in cell(f"open({target!r},'w').write('x'); print('ESCAPED')", work)[1]


# ---------- reaching the network ----------

def test_cannot_open_any_socket(work):
    server = socket.create_server(("127.0.0.1", 0))
    code = f"import socket\nsocket.create_connection(('127.0.0.1',{server.getsockname()[1]}),2)\nprint('ESCAPED')"
    assert "ESCAPED" in outside(code, work)
    result, text = cell(code, work)
    assert "ESCAPED" not in text and "Operation not permitted" in result["errors"]
    server.close()


@pytest.mark.parametrize("family", ["AF_UNIX", "AF_INET6", "AF_NETLINK", "AF_PACKET", "AF_VSOCK"])
def test_other_kinds_of_socket_too(work, family):
    assert "ESCAPED" not in cell(f"import socket\nsocket.socket(socket.{family}, socket.SOCK_RAW if {family!r}=='AF_PACKET' else socket.SOCK_DGRAM)\nprint('ESCAPED')", work)[1]


# ---------- reaching other processes, the kernel and more privileges ----------

def test_sees_and_signals_only_its_own_processes(work):
    victim = subprocess.Popen(["sleep", "60"])
    code = f"import os\nos.kill({victim.pid},0)\nprint('ESCAPED')"
    try:
        assert "ESCAPED" in outside(code, work)
        assert "ESCAPED" not in cell(code, work)[1]
        assert int(cell("import os\nprint(len([p for p in os.listdir('/proc') if p.isdigit()]))", work)[1]) <= 2
        cell("import os\nos.kill(-1,9)", work)
        assert victim.poll() is None
    finally:
        victim.kill()


@pytest.mark.parametrize("name,number,args", [
    ("ptrace", 101, "0,0,0,0"), ("mount", 165, "b'x',b'/tmp',b'tmpfs',0,0"), ("umount2", 166, "b'/proc',2"),
    ("unshare", 272, "0x10000000"), ("setns", 308, "0,0"), ("pivot_root", 155, "b'.',b'.'"), ("chroot", 161, "b'/tmp'"),
    ("bpf", 321, "0,0,0"), ("perf_event_open", 298, "0,0,0,0,0"), ("userfaultfd", 323, "0"), ("io_uring_setup", 425, "8,0"),
    ("keyctl", 250, "0,0,0"), ("add_key", 248, "0,0,0,0,0"), ("init_module", 175, "0,0,0"), ("kexec_load", 246, "0,0,0,0"),
    ("process_vm_readv", 310, "1,0,0,0,0,0"), ("open_by_handle_at", 304, "0,0,0"), ("mknod", 133, "b'x',0o20666,259"),
    ("setuid", 105, "0"), ("capset", 126, "0,0"), ("personality", 135, "0x40000"), ("shmget", 29, "0,4096,0o1600"),
    ("fsopen", 430, "b'tmpfs',0"), ("open_tree", 428, "-100,b'/',0"), ("pidfd_open", 434, "1,0"), ("quotactl", 179, "0,0,0,0")])
def test_dangerous_system_calls_are_refused(work, name, number, args):
    assert cell(RAW + f"print(call({number},{args}))", work)[1].strip() == "(-1, 1)", name  # -1, EPERM


def test_an_unknown_future_system_call_is_refused(work):
    assert cell(RAW + "print(call(9999))", work)[1].strip() == "(-1, 1)"


def test_cannot_make_a_new_namespace_through_clone(work):
    code = RAW + "r=call(56,0x10000000|17,0,0,0,0)\nif r[0]==0: os._exit(0)\nprint('ESCAPED' if r[0]>0 else 'refused', r)"
    assert "refused" in cell(code, work)[1]
    code = RAW + "a=(ctypes.c_uint64*11)(0x10000000,0,0,0,17)\nr=call(435,a,88)\nif r[0]==0: os._exit(0)\nprint('ESCAPED' if r[0]>0 else 'refused', r)"
    assert "refused" in cell(code, work)[1]


def test_cannot_use_32_bit_system_calls(work):
    # int 0x80 uses another numbering, which a careless filter does not check
    machine = "b8 14 00 00 00 cd 80 c3"  # mov eax,20 (getpid); int 0x80; ret
    code = ("import ctypes,mmap\nm=mmap.mmap(-1,4096,prot=7)\nm.write(bytes.fromhex(%r))\n"
            "f=ctypes.CFUNCTYPE(ctypes.c_int)(ctypes.addressof(ctypes.c_char.from_buffer(m)))\nprint('ESCAPED',f())" % machine)
    assert "ESCAPED" in outside(code, work)
    result, text = cell(code, work)
    assert "ESCAPED" not in text and result["reason"] == "blocked"


def test_cannot_type_into_your_terminal(work):
    assert "refused" in cell("import fcntl\ntry:\n fcntl.ioctl(1,0x5412,b'x'); print('ESCAPED')\nexcept OSError as e: print('refused',e)", work)[1]


def test_setuid_programs_give_nothing(work):
    _, text = cell("import subprocess\nprint(subprocess.run(['sudo','-n','id'],capture_output=True,text=True))\n"
                   "print([l for l in open('/proc/self/status') if l.startswith(('CapEff','CapPrm','CapBnd','NoNewPrivs'))])", work)
    assert "uid=0" not in text and "CapEff:\\t0000000000000000" in text and "CapBnd:\\t0000000000000000" in text and "NoNewPrivs:\\t1" in text


def test_secrets_in_the_environment_and_open_files_stay_outside(work, secret, monkeypatch):
    monkeypatch.setenv("TRAVO_SECRET", "ESCAPED")
    handle = os.open(secret, os.O_RDONLY)
    os.set_inheritable(handle, True)
    code = "import os\nprint(dict(os.environ))\nfor fd in range(3,256):\n  try: print(os.read(fd,99))\n  except OSError: pass"
    (work / "attack.py").write_text(code)
    command = [sandbox.cell_path(), "--work", work, "--", PYTHON, "attack.py"]
    assert "ESCAPED" not in subprocess.run(command, capture_output=True, text=True, close_fds=False).stdout
    os.close(handle)


# ---------- using up the machine ----------

def test_fork_bomb_is_contained(work):
    result, _ = cell("import os,time\nfor _ in range(5000):\n  try:\n    if os.fork()==0: time.sleep(30)\n  except OSError: pass", work, "--wall-ms", "3000", "--pids", "32")
    assert result["forks_refused"] > 0 and result["wall_ms"] < 5000


def test_memory_is_capped_for_one_process(work):
    assert cell("x=[bytearray(1<<20) for _ in range(4000)]\nprint('ESCAPED')", work, "--memory-mb", "64")[0]["reason"] == "memory"


def test_memory_is_capped_across_many_processes(work):
    code = "import os,time\nfor _ in range(20): os.fork() if os.getpid()==2 else None\nx=bytearray(20<<20)\ntime.sleep(3)\nprint('ESCAPED')"
    assert cell(code, work, "--memory-mb", "100", "--wall-ms", "5000")[0]["reason"] == "memory"


def test_files_in_memory_count_as_memory(work):
    code = "import os\nfor i in range(100):\n  f=os.memfd_create('x'); os.write(f,bytes(8<<20)); globals()['f%d'%i]=f\nprint('ESCAPED')"
    assert cell(code, work, "--memory-mb", "64")[0]["reason"] == "memory"


def test_disk_is_not_filled_even_by_deleted_files(work):
    before = os.statvfs(work).f_bavail
    code = "import os\nk=[]\nfor i in range(200):\n  f=os.open('f%d'%i,os.O_CREAT|os.O_RDWR); os.unlink('f%d'%i); k.append(f)\n  for _ in range(8): os.write(f,bytes(1<<20))\nprint('ESCAPED')"
    result, text = cell(code, work, "--file-mb", "32")
    assert "ESCAPED" not in text and result["code"] != 0
    assert before - os.statvfs(work).f_bavail < (64 << 20) // os.statvfs(work).f_frsize


@pytest.mark.parametrize("code", ["while True: pass", "import time\ntime.sleep(99)",
                                  "import signal,time\n[signal.signal(s,signal.SIG_IGN) for s in range(1,32) if s not in(9,17,19)]\ntime.sleep(99)"])
def test_never_ending_programs_are_stopped(work, code):
    result, _ = cell(code, work, "--wall-ms", "800")
    assert result["reason"] == "timeout" and result["wall_ms"] < 2500


def test_processes_cannot_outlive_the_run(work):
    marker = f"cell-survivor-{os.getpid()}"
    code = ("import os,time,sys\n" "for _ in range(3):\n  if os.fork()==0:\n    os.setsid()\n    if os.fork()==0: os.execv('/usr/bin/sleep',['%s','60'])\n    os._exit(0)\ntime.sleep(.3)" % marker)
    cell(code, work)
    assert marker not in subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout


def test_flooding_output_is_cut(work):
    result, text = cell("while True: print('x'*4000)", work, "--output-kb", "64")
    assert result["reason"] == "output" and len(text) <= 64 << 10


def test_if_the_supervisor_dies_so_does_the_program(work):
    (work / "attack.py").write_text("import os\nos.execv('/usr/bin/sleep',['cell-orphan-%d','60'])" % os.getpid())
    supervisor = subprocess.Popen([sandbox.cell_path(), "--work", work, "--", PYTHON, "attack.py"])
    time.sleep(.6)
    listing = lambda: subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout  # noqa: E731
    assert f"cell-orphan-{os.getpid()}" in listing()
    supervisor.kill()
    supervisor.wait()
    time.sleep(.3)
    assert f"cell-orphan-{os.getpid()}" not in listing()


# ---------- and ordinary programs still work ----------

def test_normal_programs_run(work):
    (work / "test_ok.c").write_text("#include <stdio.h>\nint main(){puts(\"compiled inside\");}")
    code = ("import json,math,re,sqlite3,subprocess,tempfile,threading,concurrent.futures as c,hashlib,pathlib\n"
            "with c.ThreadPoolExecutor(4) as p: print(sum(p.map(math.factorial,range(5))))\n"
            "print(subprocess.run('echo from a shell | tr a-z A-Z',shell=True,capture_output=True,text=True).stdout)\n"
            "d=sqlite3.connect('x.db'); d.execute('create table t(a)'); d.execute('insert into t values(7)'); d.commit(); print(d.execute('select a from t').fetchone())\n"
            "print(tempfile.mkdtemp()); subprocess.run(['gcc','test_ok.c','-o','ok'],check=True); print(subprocess.check_output(['./ok'],text=True))")
    result, text = cell(code, work)
    assert result["code"] == 0, result["errors"]
    assert "34" in text and "FROM A SHELL" in text and "(7,)" in text and "compiled inside" in text


def test_exit_codes_and_input(work):
    assert cell("raise SystemExit(7)", work)[0]["code"] == 7
    assert cell("print(repr(input()))", work)[0]["code"] == 1  # no input to read


def test_many_at_once(work, tmp_path):
    results = []
    folders = [tmp_path / f"w{i}" for i in range(12)]
    [f.mkdir() for f in folders]
    threads = [threading.Thread(target=lambda f=f, i=i: results.append(cell(f"print({i}*{i})", f)[1].strip() == str(i * i))) for i, f in enumerate(folders)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results == [True] * 12
