# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""0.5.3: the note that YouTube is blocking playback goes away as soon as something else plays."""
import pytest

from future_music.sources import Online, Track

from test_music052 import BlockedYDL, song, window


def blocked_window(tmp_path, monkeypatch):
    from future_music.app import MSG_BLOCKED_STOP
    BlockedYDL.looked_up = []
    w, engines, wait = window(tmp_path, monkeypatch, Online(BlockedYDL))
    w.autoplay_on = lambda: False
    w.play_list([song(n) for n in range(1, 6)], 0)
    assert wait(lambda: w.toast.isVisible() and w.toast.text() == MSG_BLOCKED_STOP)
    return w, engines, wait


@pytest.mark.parametrize("source, ref", [("radio", "https://radio.invalid/live"),
                                         ("podcast", "https://pod.invalid/ep1.mp3"),
                                         ("local", "/music/own.flac")])
def test_blocked_note_goes_when_something_plays(tmp_path, monkeypatch, source, ref):
    w, engines, wait = blocked_window(tmp_path, monkeypatch)
    w.play_list([Track(source, ref, "Something else", "", "", 0, "", {})], 0)
    assert wait(lambda: any(e.url == ref and e.on for e in engines))
    assert not w.toast.isVisible()
    w.close()


def test_blocked_note_stays_until_something_plays(tmp_path, monkeypatch):
    w, engines, wait = blocked_window(tmp_path, monkeypatch)
    w.player.playing.emit(False)                 # nothing is playing: the reason must stay on screen
    wait(lambda: False, 300)
    assert w.toast.isVisible()
    w.close()


def test_other_notes_are_left_alone(tmp_path, monkeypatch):
    w, engines, wait = blocked_window(tmp_path, monkeypatch)
    w.toast.show_text("Added to Liked songs.")
    w.player.playing.emit(True)
    assert w.toast.isVisible() and w.toast.text() == "Added to Liked songs."
    w.close()
