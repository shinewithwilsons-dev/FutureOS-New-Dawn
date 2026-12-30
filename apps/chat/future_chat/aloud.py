# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Reading one message aloud: a process of its own, so its memory is given back at the end and stopping it is instant.

The words come in on stdin, never on the command line where other programs could see them. It only plays sound:
the microphone is not opened. It takes the same "one conversation at a time" place as talking does.
"""
from __future__ import annotations

import queue
import subprocess
import sys
import threading

from future_orb import voice
from future_orb.speech import Sentences

from .aloud_codes import NO_FILES, NO_SOUND, TAKEN


def main() -> int:
    s = Sentences()
    parts = s.feed(sys.stdin.read()) + s.finish()
    place = voice.only_one(1)
    if place is None:
        return TAKEN
    try:
        models = voice.Models()
    except Exception as e:                                    # noqa: BLE001
        print(f"aloud: {e!r}", file=sys.stderr)
        return NO_FILES
    ready: queue.Queue = queue.Queue(maxsize=3)               # the next sentence is made while this one plays

    def make() -> None:
        for p in parts:
            try:
                ready.put(models.speak(p))
            except Exception as e:                            # noqa: BLE001 - one odd sentence is left out
                print(f"aloud: {e!r}", file=sys.stderr)
        ready.put(None)
    threading.Thread(target=make, daemon=True).start()
    player = None
    while (sound := ready.get()) is not None:
        rate, pcm = sound
        if player is None:
            player = subprocess.Popen(voice.play_command(rate), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, preexec_fn=voice._die_with_parent)
        try:
            player.stdin.write(pcm + b"\0\0" * (rate // 5))
            player.stdin.flush()
        except OSError:
            return NO_SOUND
    if player:
        player.stdin.close()
        return NO_SOUND if player.wait() else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
