"""0.2.4: real-time protection is only called "on" when it is; one test for each fault found in 0.6.7."""
import json
import os

import pytest

from future_shield import checks

ACTIVE = lambda cmd: (0, "active")          # noqa: E731  the service runs in every one of these


@pytest.fixture
def say(tmp_path):
    def make(watching, not_watching=(), ready=True, pid=None):
        f = tmp_path / "realtime.json"
        f.write_text(json.dumps({"pid": pid or os.getpid(), "ready": ready, "watching": list(watching),
                                 "not_watching": [{"path": p, "why": w} for p, w in not_watching]}))
        return checks.realtime(ACTIVE, status=f)
    return make


def test_on(say):
    s = say(["/home", "/media", "/media/ann/STICK"])
    assert s.level == checks.GOOD and s.message.startswith("On.")


def test_fault_1_usb_stick_not_watched(say):
    s = say(["/home", "/media"], [("/media/ann/STICK", "the scanner could not watch all of it")])
    assert s.level == checks.WARN and s.message.startswith("Partly on.") and "STICK" in s.message and "could not watch" in s.message


def test_fault_2_disk_inside_home_stops_home(say):
    s = say(["/media"], [("/home", "the scanner could not watch all of it")])
    assert s.level == checks.BAD and s.message.startswith("Off for your home folder") and s.fix_command


def test_fault_3_too_many_folders(say):
    s = say([], [("/home", "there are more folders than Linux can watch"), ("/media", "there are more folders than Linux can watch")])
    assert s.level == checks.BAD and s.message.startswith("Off") and s.message.count("more folders") == 1


@pytest.mark.parametrize("text", [None, "", "{}", "[]", '{"pid": 1, "ready": true, "watching": 3, "not_watching": []}'])
def test_active_service_alone_is_never_on(tmp_path, text):
    f = tmp_path / "x.json"
    if text is not None:
        f.write_text(text)
    assert checks.realtime(ACTIVE, status=f).level == checks.WARN


def test_watcher_died_or_still_starting(say):
    assert say(["/home"], pid=2 ** 22 + 1).message.startswith("Off.")
    assert say([], ready=False).level == checks.WARN and say(["/home"], ready=False).level == checks.WARN
    assert say([]).level != checks.GOOD


def test_service_off(tmp_path):
    (tmp_path / "main.cvd").write_text("")
    s = checks.realtime(lambda cmd: (3, "inactive"), db_dir=tmp_path)
    assert s.level == checks.BAD and s.message.startswith("Off.")
