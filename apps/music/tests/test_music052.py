# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""0.5.2: say so when YouTube refuses a song and move on (stopping after three in a row), and an artist's
About box that still says something useful when Wikipedia has no bio."""
import logging
import os
import time
import urllib.error
import urllib.parse

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from future_music.info import Info, about_line, facts
from future_music.library import Library
from future_music.sources import Archive, Lyrics, Online, Podcasts, Radio, Track

from test_music import FEED, FakeYDL, archive_get, fake_engines, pod_get

BOT = ("ERROR: [youtube] {vid}: Sign in to confirm you\u2019re not a bot. Use --cookies-from-browser or --cookies "
       "for the authentication.")


class BlockedYDL(FakeYDL):
    """Search works; every song's stream is refused the way YouTube refuses it today."""
    looked_up: list = []

    def extract_info(self, what, download=False):
        if what.startswith("ytsearch") or "list=" in what or download:
            return super().extract_info(what, download)
        BlockedYDL.looked_up.append(what)
        raise RuntimeError(BOT.format(vid=what.rsplit("=", 1)[-1]))


def song(n):
    return Track("online", f"v{n}", f"Song {n}", "Artist", "", 200, "",
                 {"url": f"https://www.youtube.com/watch?v=v{n}"})


def window(tmp_path, monkeypatch, online, info=None):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("HOME", str(tmp_path))
    from PySide6.QtWidgets import QApplication
    from future_music.app import Art, MusicWindow
    monkeypatch.setattr(Art, "_load", lambda self, src: None)
    app = QApplication.instance() or QApplication([])
    lib = Library(tmp_path / "lib.db")
    lib.set("youtube", True)

    engines = fake_engines()
    w = MusicWindow(lib, online, Radio(lambda u, p=None: [], base="https://r"), Lyrics(lambda u, p=None: {}),
                    [tmp_path], Archive(archive_get), Podcasts(pod_get, lambda url: FEED), engines=engines,
                    mpris=False, info=info)
    w.show()

    def wait(cond, ms=8000):
        end = time.time() + ms / 1000
        while time.time() < end and not cond():
            app.processEvents()
            time.sleep(0.01)
        return cond()
    return w, engines, wait


# ---------------------------------------------------------------- YouTube refusing songs
def test_youtube_blocked_words():
    from future_music.app import youtube_blocked
    assert youtube_blocked(BOT.format(vid="abc"))
    assert youtube_blocked("ERROR: unable to download video data: HTTP Error 403: Forbidden")
    assert youtube_blocked(RuntimeError("Sign in to confirm you're not a bot"))
    assert not youtube_blocked("<urlopen error [Errno -3] Temporary failure in name resolution>")
    assert not youtube_blocked("Video unavailable")


def test_blocked_songs_skip_then_stop(tmp_path, monkeypatch, caplog):
    from future_music.app import MSG_BLOCKED_SKIP, MSG_BLOCKED_STOP
    BlockedYDL.looked_up = []
    w, engines, wait = window(tmp_path, monkeypatch, Online(BlockedYDL))
    shown = []
    w.player.message.connect(shown.append)
    w.player.alert.connect(lambda m: shown.append("ALERT:" + m))
    w.autoplay_on = lambda: False
    caplog.set_level(logging.WARNING, logger="future-music")

    w.play_list([song(n) for n in range(1, 6)], 0)
    # the first refusal is explained, and the next song is tried by itself
    assert wait(lambda: MSG_BLOCKED_SKIP in shown)
    assert wait(lambda: any(u.endswith("v2") for u in BlockedYDL.looked_up))
    # after three in a row it stops trying and says why; the message stays up
    assert wait(lambda: "ALERT:" + MSG_BLOCKED_STOP in shown)
    assert w.player.blocked == 3
    assert w.toast.isVisible() and w.toast.text() == MSG_BLOCKED_STOP and not w.toast.timer.isActive()
    time.sleep(2)
    wait(lambda: False, 2000)
    tried = [u.rsplit("=", 1)[-1] for u in BlockedYDL.looked_up]
    assert "v4" not in tried and "v5" not in tried        # it doesn't keep hammering YouTube
    assert w.queue.current.ref == "v3"
    assert not engines[0].url and not engines[1].url       # nothing was handed to the audio engine
    # each refusal is written to the log with YouTube's own words
    lines = [r.getMessage() for r in caplog.records if r.name == "future-music"]
    assert len(lines) == 3 and all("Sign in to confirm" in x for x in lines) and "v1" in lines[0]

    # choosing a song yourself gives YouTube another go
    n = len(BlockedYDL.looked_up)
    w.play_list([song(9)], 0)
    assert wait(lambda: len(BlockedYDL.looked_up) > n)
    assert wait(lambda: w.player.blocked == 1)
    w.close()


def test_a_song_that_plays_resets_the_count(tmp_path, monkeypatch):
    from future_music.app import MSG_BLOCKED_SKIP

    class SometimesYDL(BlockedYDL):
        def extract_info(self, what, download=False):
            if what.endswith("v2"):                  # this one YouTube lets through
                return {"url": "https://example.invalid/v2.m4a", "http_headers": {}}
            return super().extract_info(what, download)
    BlockedYDL.looked_up = []
    w, engines, wait = window(tmp_path, monkeypatch, Online(SometimesYDL))
    w.autoplay_on = lambda: False
    shown = []
    w.player.message.connect(shown.append)
    w.play_list([song(1), song(2), song(3)], 0)
    assert wait(lambda: MSG_BLOCKED_SKIP in shown)
    assert wait(lambda: any(e.url.endswith("v2.m4a") for e in engines))
    assert w.player.blocked == 0                       # it played, so the count starts again
    w.close()


def test_refused_stream_address_from_mpv(tmp_path, monkeypatch):
    """The address worked once, but the audio engine is now refused (403) and looking it up again is refused too."""
    from future_music.app import MSG_BLOCKED_SKIP

    class OnceYDL(BlockedYDL):
        first = True

        def extract_info(self, what, download=False):
            if OnceYDL.first and what.endswith("v1"):      # only song 1, only the first time it's asked
                OnceYDL.first = False
                return {"url": "https://example.invalid/v1.m4a", "http_headers": {}}
            return super().extract_info(what, download)
    BlockedYDL.looked_up = []
    w, engines, wait = window(tmp_path, monkeypatch, Online(OnceYDL))
    w.autoplay_on = lambda: False
    shown = []
    w.player.message.connect(shown.append)
    w.play_list([song(1), song(2), song(3), song(4)], 0)
    assert wait(lambda: any(e.url.endswith("v1.m4a") for e in engines))
    assert w.player.track.ref == "v1" and w.player.blocked == 0
    shown.clear()
    w.player.cur.failed.emit("HTTP error 403 Forbidden")   # mpv: the address is refused
    assert wait(lambda: MSG_BLOCKED_SKIP in shown)         # looked up again, refused: say so and move on
    assert w.player.blocked == 1
    assert wait(lambda: w.player.track.ref == "v2")        # and the next song is tried
    w.close()


# ---------------------------------------------------------------- an artist with no Wikipedia bio
def orchestra_get(url, params=None):
    """Deezer and MusicBrainz know the orchestra; Wikipedia has no page under its German name."""
    url = urllib.parse.unquote(url)
    if "deezer.com/search/artist" in url:
        return {"data": [{"name": "hr-Sinfonieorchester", "picture_big": "https://pics/hr.jpg", "nb_fan": 129,
                          "nb_album": 22}]}
    if "wikipedia.org" in url:
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
    if "musicbrainz.org" in url:
        return {"artists": [{"name": "hr-Sinfonieorchester", "type": "Orchestra",
                             "area": {"name": "Frankfurt am Main"}, "life-span": {"begin": "1929"},
                             "tags": [{"name": "classical", "count": 3}, {"name": "german", "count": 1}]}]}
    return {"data": []}


def test_about_line_without_a_bio():
    inf = Info(orchestra_get, 0).artist("hr-Sinfonieorchester")
    assert "bio" not in inf and "link" not in inf
    assert facts(inf) == "Orchestra from Frankfurt am Main, since 1929 · classical · 129 fans"
    assert about_line(inf) == "Orchestra from Frankfurt am Main, since 1929 · classical · 129 fans · 22 albums"
    # with a bio, the line stays as it was
    assert about_line({**inf, "bio": "The Frankfurt Radio Symphony is…"}) == facts(inf)
    # Deezer alone still gives something to show
    assert about_line({"albums": 1, "description": "German symphony orchestra"}) == \
        "German symphony orchestra · 1 album"
    assert about_line({}) == ""


def test_artist_page_leaves_out_the_empty_bio(tmp_path, monkeypatch):
    w, _engines, wait = window(tmp_path, monkeypatch, Online(FakeYDL), info=Info(orchestra_get, 0))
    w.open_artist("hr-Sinfonieorchester")
    assert wait(lambda: w.artist_about.isVisible())
    assert w.about_facts.text().startswith("Orchestra from Frankfurt am Main, since 1929")
    assert "22 albums" in w.about_facts.text()
    assert not w.about_bio.isVisible() and not w.about_link.isVisible()
    w.close()
