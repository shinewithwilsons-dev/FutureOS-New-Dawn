# SPDX-FileCopyrightText: © 2026 Toparma Ltd
import json

import pytest

from future_welcome import glass

BIG, SMALL = 16_000_000, 4_000_000


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "future-os").mkdir()
    return tmp_path


@pytest.mark.parametrize("choice,gpu,mem,contrast,want", [
    ("auto", True, BIG, False, "glass"), ("auto", True, SMALL, False, "lite"), ("auto", False, BIG, False, "lite"),
    ("auto", False, SMALL, False, "solid"), ("auto", True, BIG, True, "solid"), ("glass", False, SMALL, False, "glass"),
    ("solid", True, BIG, False, "solid"), ("lite", True, BIG, True, "lite"), ("auto", True, 0, False, "glass")])
def test_pick(choice, gpu, mem, contrast, want):
    level, why = glass.pick(choice, gpu, mem, contrast)
    assert level == want and why.endswith(".")


def test_memory_and_renderer():
    assert glass.memory_kb("MemTotal:        8036512 kB\nMemFree: 1 kB") == 8036512
    assert glass.renderer_from("x\nOpenGL renderer string: llvmpipe (LLVM 19)\n") == "llvmpipe (LLVM 19)"
    assert not glass.has_graphics("llvmpipe (LLVM 19)") and glass.has_graphics("Mesa Intel(R) UHD 620")
    assert not glass.has_graphics(glass.renderer_from("Compositing Type: QPainter"))
    assert glass.renderer_from("") == ""


def test_no_graphics_card_at_all(tmp_path):
    assert not glass.has_graphics("", tmp_path)


def test_ini_keeps_everything_else():
    text = "# mine\n[A]\nx=1\n\n[B]\nname=old\nz=2\n"
    new = glass.ini_set(text, "B", "name", "new")
    assert new == text.replace("old", "new")
    new = glass.ini_set(text, "A", "y", "5")
    assert new == "# mine\n[A]\nx=1\ny=5\n\n[B]\nname=old\nz=2\n"
    assert glass.ini_get(glass.ini_set("", "C", "k", "v"), "C", "k") == "v"
    assert glass.ini_set(new, "A", "y", "5") == new
    assert glass.ini_get("[A][B]\nk=1\n[A]\nk=2\n", "A", "k") == "2"


def test_step_down_at_login(home, monkeypatch):
    calls = []

    def run(cmd, timeout=15):
        calls.append(cmd)
        return "OpenGL renderer string: llvmpipe\n" if "supportInformation" in cmd[-1] else ""
    monkeypatch.setattr(glass, "memory_kb", lambda *_: SMALL)
    (home / "plasmarc").write_text("[Theme]\nname=future-glass\n")
    level, why = glass.apply(True, run=run)
    assert level == "solid" and "graphics" in why and glass.level() == "solid"
    assert ["plasma-apply-desktoptheme", "future-glass-solid"] in calls
    assert "blurEnabled=false" in (home / "kwinrc").read_text() and "FutureGlassSolidLight" in (home / "kwinrc").read_text()
    calls.clear()                                    # the next login changes nothing and disturbs nobody
    glass.apply(True, run=run)
    assert len(calls) == 1


def test_users_own_style_is_left_alone(home):
    (home / "plasmarc").write_text("[Theme]\nname=oxygen\n")
    (home / "kwinrc").write_text("[org.kde.kdecoration2]\nlibrary=org.kde.breeze\ntheme=Breeze\n")
    glass.apply(False)
    assert "oxygen" in (home / "plasmarc").read_text() and "theme=Breeze" in (home / "kwinrc").read_text()
    glass.apply(False, force=True)                   # until they ask for a level themselves
    assert "future-glass" in (home / "plasmarc").read_text() and "FutureGlass" in (home / "kwinrc").read_text()


def test_dark_frames(home):
    (home / "future-os/look.json").write_text(json.dumps({"mode": "dark", "glass": "glass"}))
    assert glass.apply(False)[0] == "glass"
    assert "theme=__aurorae__svg__FutureGlassDark" in (home / "kwinrc").read_text()


def test_broken_files_do_not_stop_a_login(home):
    (home / "future-os/look.json").write_text("{broken")
    (home / "future-os/glass.json").write_text("[]")
    assert glass.main(["before"]) == 0 and glass.level() in glass.LEVELS


@pytest.mark.parametrize("answer,restarts", [("done\n", 0), ("swapped\n", 1), ("", 0)])
def test_names_under_icons(home, answer, restarts):
    calls = []

    def run(cmd, timeout=15):
        calls.append(cmd)
        return answer
    assert glass.names_shown()
    assert glass.set_names(False, run) is bool(answer) and not glass.names_shown()
    assert "var on = false" in calls[0][-1] and sum(c[0] == "systemctl" for c in calls) == restarts
