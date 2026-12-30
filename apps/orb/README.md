# Future Orb 0.6

A small round button that floats above your windows. Click it to talk to Ultron, the assistant on this PC.
Drag to move it. Right-click for: type instead, new conversation, Ultron in a terminal, stop or resume Future
Pilot, hide the orb.

- Starts at login. Meta+Space (`future-orb --open`) opens the panel for typing, Meta+Shift+Space
  (`future-orb --talk`) starts talking. Esc hides the panel and ends the conversation.
- Green means the microphone is on. A turning arc means thinking, a pulsing amber ring means speaking.

## Command screen
`future-orb --hud` (Meta+U) opens `hud.py`: the full-screen dashboard, drawn in code at 1600 x 900 and scaled. Its
inner screens are in `hudpages.py`, the figures come from `sysinfo.py` (/proc and /sys only) and the task list from
`tasks.py`. The Antivirus page needs the `future_shield` package in the same Python; without it the page says so.
It animates only while it is the window in front, and is destroyed when closed.

## Voice
`talk.py` runs one conversation; `voice.py` is the speech engine, a separate process that lives only as long as
the conversation, so its memory (about 450 MB) is all given back. Moonshine tiny hears, Silero finds the ends of
sentences and a Piper voice speaks, all through sherpa-onnx, offline. Nothing is recorded.

Install with `pip install ".[voice]"`, plus `parec` and `pacat` (pulseaudio-utils) and the speech files in
`/opt/future-voice` (`listen/`, `vad/`, `espeak-ng-data/`, `voices/<name>/`; the kit's hook 1690 fetches them).
`future-voice status` shows what is missing, and `future-voice say "Hello"` tries the speaker.

For tests with no sound card, set `FUTURE_VOICE_RECORD` and `FUTURE_VOICE_PLAY` to commands that write or read
raw 16-bit mono sound (16 kHz in; `{rate}` is filled in for playing), such as `cat question.raw`.

![screenshot](screenshot.png)
