"""Tries to misuse the installed helper. Run as root in a throw-away system:

    pytest test_misuse.py            (needs /usr/libexec/future-shield-scan, the user future-scan and two test users)

A stand-in for clamd records every file it is handed, so the tests see exactly what got through.
"""
import array
import os
import shutil
import signal
import socket
import stat
import subprocess
import threading
import time

import pytest

EXE, SOCK = "/usr/libexec/future-shield-scan", "/run/clamav/clamd.ctl"
ALICE, BOB = 4001, 4002
pytestmark = [pytest.mark.skipif(os.getuid() != 0 or not os.path.exists(EXE), reason="needs root and the helper"),
              pytest.mark.skipif(subprocess.run(["pidof", "clamd"], capture_output=True).returncode == 0,
                  reason="a real virus scanner is running here; this would take its place")]
SECRET = b"bob's secret"


class Clamd:
    def __init__(self, uid=0):
        self.got, self.words, self.answer, self.slow = [], [], b"fd[9]: OK\0", 0
        if os.path.lexists(SOCK):
            os.unlink(SOCK)
        self.s = socket.socket(socket.AF_UNIX)
        os.seteuid(uid)
        self.s.bind(SOCK)
        self.s.listen(50)
        os.seteuid(0)
        os.chmod(SOCK, 0o666)
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            threading.Thread(target=self.one, args=(c,), daemon=True).start()

    def one(self, c):
        word = b""
        while not word.endswith(b"\0"):
            x = c.recv(1)
            if not x:
                return
            word += x
        self.words.append(word)
        if word == b"zPING\0":
            c.sendall(b"PONG\0")
        elif word == b"zFILDES\0":
            _, anc, _, _ = c.recvmsg(1, socket.CMSG_SPACE(4))
            fds = array.array("i", anc[0][2])
            import fcntl
            self.got.append((os.pread(fds[0], 100, 0), fcntl.fcntl(fds[0], fcntl.F_GETFL) & os.O_ACCMODE))
            [os.close(x) for x in fds]
            time.sleep(self.slow)
            c.sendall(self.answer)
        c.close()


@pytest.fixture
def clamd():
    c = Clamd()
    yield c
    c.s.close()


@pytest.fixture
def d():
    p = "/tmp/misuse"
    shutil.rmtree(p, ignore_errors=True)
    os.mkdir(p)
    os.chmod(p, 0o755)
    for n, u in (("alice", ALICE), ("bob", BOB)):
        os.mkdir(f"{p}/{n}")
        os.chown(f"{p}/{n}", u, u)
        os.chmod(f"{p}/{n}", 0o700)
    put(f"{p}/bob/secret", SECRET, BOB)
    put(f"{p}/open-dir-secret", SECRET, BOB, 0o600)
    put(f"{p}/alice/mine", b"mine", ALICE, 0o600)
    yield p


def put(path, data, uid, mode=0o600):
    with open(path, "wb") as f:
        f.write(data)
    os.chown(path, uid, uid)
    os.chmod(path, mode)


def ask(*paths, uid=ALICE, groups=(), args=(), raw=None, **kw):
    r = subprocess.run([EXE, *args], input=raw if raw is not None else b"".join(os.fsencode(p) + b"\0" for p in paths),
                       capture_output=True, user=uid, group=uid, extra_groups=list(groups), timeout=60, **kw)
    lines = sorted((x.split("\t") for x in r.stdout.decode().splitlines()), key=lambda x: int(x[0]))
    return r.returncode, [x[1] for x in lines], r


def test_own_files_are_checked_read_only(clamd, d):
    code, said, r = ask(d + "/alice/mine")
    assert (code, said) == (0, ["OK"]) and clamd.got == [(b"mine", os.O_RDONLY)]
    clamd.answer = b"fd[9]: Eicar-Test-Signature FOUND\0"
    assert b"0\tFOUND\t\tEicar-Test-Signature\n" == ask(d + "/alice/mine")[2].stdout


def test_other_users_files(clamd, d):
    code, said, r = ask(d + "/bob/secret", d + "/open-dir-secret", "/etc/shadow", d + "/bob/../bob/secret")
    assert code == 0 and said == ["ERROR"] * 4 and clamd.got == [] and SECRET not in r.stdout + r.stderr


def test_group_permissions_are_the_callers(clamd, d):
    put(d + "/shared", b"team", BOB, 0o640)
    os.chown(d + "/shared", BOB, 4242)
    assert ask(d + "/shared")[1] == ["ERROR"] and ask(d + "/shared", groups=[4242])[1] == ["OK"]


def test_files_only_the_scan_user_can_read(clamd, d):
    import pwd
    put(d + "/scanner-only", b"x", pwd.getpwnam("future-scan").pw_uid, 0o400)
    assert ask(d + "/scanner-only")[1] == ["ERROR"] and not clamd.got


def test_links(clamd, d):
    os.symlink(d + "/bob/secret", d + "/alice/link")
    os.symlink(d + "/bob", d + "/alice/dir")
    os.symlink(d + "/alice/mine", d + "/alice/ok-link")
    os.symlink("/etc/shadow", d + "/alice/shadow")
    assert ask(*[f"{d}/alice/{x}" for x in ("link", "dir/secret", "ok-link", "shadow")])[1] == ["ERROR"] * 4
    assert not clamd.got


def test_swapping_a_file_for_a_link_while_it_is_opened(clamd, d):
    """The classic trick: a harmless file is checked, and a link to somebody else's is opened."""
    stop = threading.Event()
    p = d + "/alice/flip"

    def flip():
        while not stop.is_set():
            put(p + "1", b"mine", ALICE)
            os.replace(p + "1", p)
            os.symlink(d + "/bob/secret", p + "2")
            os.replace(p + "2", p)
    t = threading.Thread(target=flip)
    t.start()
    try:
        said = ask(*[p] * 20000)[1]
    finally:
        stop.set()
        t.join()
    assert len(said) == 20000 and {"OK", "ERROR"} == set(said)      # both sides of the race were hit
    assert all(x[0] in (b"mine", b"") for x in clamd.got)


def test_only_ordinary_files(clamd, d):
    os.mkfifo(d + "/alice/pipe")
    os.chown(d + "/alice/pipe", ALICE, ALICE)
    odd = [d + "/alice/pipe", d + "/alice", "/dev/zero", "/dev/tty", "/proc/self/mem", "/proc/self/environ", "/proc/1/environ",
           "/sys/kernel/uevent_seqnum", SOCK, "alice/mine", "", d + "/none", "-", "--help"]
    code, said, _ = ask(*odd)
    assert code == 0 and said == ["ERROR"] * len(odd) and not clamd.got


def test_wrong_input(clamd, d):
    assert ask(raw=os.fsencode(d) + b"/alice/mine")[0] == 2                 # no zero byte at the end
    assert ask(raw=b"/" + b"a" * 5000 + b"\0")[0] == 2
    assert ask(raw=b"")[0] == 0 and not clamd.got
    for a in (["--fdpass"], ["/etc/shadow"], ["--config-file=/tmp/x"], ["-h"]):
        assert ask(args=a)[0] == 2
    assert set(clamd.words) <= {b"zPING\0"}


def test_only_two_commands_ever_reach_the_scanner(clamd, d):
    put(d + "/alice/a\nzSHUTDOWN\0".replace("\0", ""), b"mine", ALICE)
    ask(d + "/alice/mine", d + "/alice/a\nzSHUTDOWN", "zSHUTDOWN", "/x\nnRELOAD")
    assert set(clamd.words) == {b"zPING\0", b"zFILDES\0"}


def test_names_and_answers_cannot_forge_a_line(clamd, d):
    put(d + "/alice/x\n1\tOK\t\t", b"mine", ALICE)
    clamd.answer = b"fd[9]: Bad\n0\tOK\t\t FOUND\0"
    out = ask(d + "/alice/x\n1\tOK\t\t")[2].stdout
    assert out == b"0\tFOUND\t\tBad?0?OK??\n"


def test_settings_from_outside_change_nothing(clamd, d):
    env = {"LD_PRELOAD": d + "/alice/evil.so", "CLAMD_CONF": "/x", "PATH": d, "RUST_BACKTRACE": "full", "TMPDIR": d + "/bob"}
    assert ask(d + "/alice/mine", env=env, cwd=d + "/alice")[1] == ["OK"]


def test_rights_are_gone_and_nobody_can_look_inside(clamd, d):
    import pwd
    scan = pwd.getpwnam("future-scan").pw_uid
    clamd.slow = 3
    p = subprocess.Popen([EXE], stdin=subprocess.PIPE, stdout=subprocess.PIPE, user=ALICE, group=ALICE, extra_groups=[])
    p.stdin.write(os.fsencode(d) + b"/alice/mine\0")
    p.stdin.flush()
    time.sleep(1)
    for t in os.listdir(f"/proc/{p.pid}/task"):
        s = dict(x.split(":\t", 1) for x in open(f"/proc/{p.pid}/task/{t}/status").read().splitlines() if ":\t" in x)
        assert s["Uid"].split() == [str(x) for x in (ALICE, scan, scan, ALICE)]
        assert {int(s[c], 16) for c in ("CapInh", "CapPrm", "CapEff", "CapAmb")} == {0} and s["NoNewPrivs"] == "1"
    for what in ("fd", "mem", "environ", "maps"):
        r = subprocess.run(["head", "-c1", f"/proc/{p.pid}/{what}"] if what != "fd" else ["ls", f"/proc/{p.pid}/fd"],
                           user=ALICE, group=ALICE, extra_groups=[], capture_output=True)
        assert r.returncode != 0, what
    subprocess.run(["kill", str(p.pid)], user=ALICE, group=ALICE, extra_groups=[], check=True)      # Cancel must work
    assert p.wait(5) == -signal.SIGTERM


def test_caller_that_stops_listening_is_not_a_finished_scan(clamd, d):
    r, w = os.pipe()
    os.close(r)
    p = subprocess.run([EXE], input=os.fsencode(d) + b"/alice/mine\0", stdout=w, user=ALICE, group=ALICE, extra_groups=[])
    os.close(w)
    assert p.returncode == 5


def test_a_false_scanner_gets_nothing(d):
    c = Clamd(uid=BOB) if os.stat("/run/clamav").st_mode & 0o002 else None
    if c is None:
        os.chmod("/run/clamav", 0o777)
        c = Clamd(uid=BOB)
    try:
        assert ask(d + "/alice/mine")[0] == 4 and not c.got
    finally:
        c.s.close()
        os.chmod("/run/clamav", 0o755)


def test_no_scanner_or_wrong_setup(clamd, d):
    os.unlink(SOCK)                             # closing it is not enough while a thread waits on it
    assert ask(d + "/alice/mine")[0] == 4
    assert ask(d + "/alice/mine", uid=0)[0] == 3
    copy = "/tmp/plain-copy"
    shutil.copy(EXE, copy)
    os.chmod(copy, 0o755)                       # not setuid: an ordinary program with no rights
    r = subprocess.run([copy], input=b"", user=ALICE, group=ALICE, extra_groups=[])
    os.unlink(copy)
    assert r.returncode == 3


def test_installed_safely():
    st = os.stat(EXE)
    assert st.st_uid == 0 and st.st_mode & stat.S_ISUID and not st.st_mode & 0o022
    import pwd
    u = pwd.getpwnam("future-scan")
    assert u.pw_shell == "/usr/sbin/nologin" and not os.path.exists(u.pw_dir)
