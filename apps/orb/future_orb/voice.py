# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The speech engine: a separate process the Orb starts for one conversation, and ends with it.

Running apart from the Orb means its memory (about 450 MB) is all given back when the conversation ends.
Everything happens on this PC; no sound is saved or sent anywhere. The microphone is open only between a
"listen" command and the "heard" or "silence" that answers it, never while Ultron is speaking.

Commands on stdin, one JSON object per line, done in order:
  {"cmd": "say", "text": …}   {"cmd": "listen"}   {"cmd": "stop"} (drop everything, at once)   {"cmd": "quit"}
Events on stdout:
  ready · listening · level (value 0-1) · hearing · heard (text) · silence (muted) · speaking (text) · error (text)
Every command may carry "turn"; events about it carry the same number, so late ones can be ignored.
"""
from __future__ import annotations

import ctypes
import fcntl
import json
import os
import queue
import shlex
import shutil
import subprocess
import sys
import threading
import time

from . import voiceconf

RATE = 16000
WINDOW = 512                 # samples the voice detector looks at (32 ms)
START_TIMEOUT = 10.0         # seconds of quiet before giving up
MAX_SPEECH = 25.0            # longest single thing said
END_SILENCE = 0.8            # a pause this long means "I've finished"
LEAD_IN = 0.45               # keep this much before the detected start: it reacts late, and "What" was lost
MUTED = 0.0004               # louder than this at least once, or the microphone is off
NO_MIC = "I can't hear a microphone. Check that one is plugged in, and chosen in System Settings, Sound."
NO_SPEAKER = "I can't play sound on this PC. Check System Settings, Sound."


BUSY = "Ultron is already talking with you in another window. Finish that conversation first, then press Talk again."


def record_command() -> list[str]:
    if os.environ.get("FUTURE_VOICE_RECORD"):
        return shlex.split(os.environ["FUTURE_VOICE_RECORD"])
    return ["parec", "--raw", f"--rate={RATE}", "--channels=1", "--format=s16le", "--latency-msec=40",
            "--client-name=Ultron", "--stream-name=Listening"]


def play_command(rate: int) -> list[str]:
    if os.environ.get("FUTURE_VOICE_PLAY"):
        return [a.replace("{rate}", str(rate)) for a in shlex.split(os.environ["FUTURE_VOICE_PLAY"])]
    return ["pacat", "--playback", "--raw", f"--rate={rate}", "--channels=1", "--format=s16le",
            "--latency-msec=120", "--client-name=Ultron", "--stream-name=Speaking"]


def _die_with_parent() -> None:
    """The recorder must never outlive this process, even if it is killed."""
    try:
        ctypes.CDLL(None).prctl(1, 15)       # PR_SET_PDEATHSIG, SIGTERM
    except (OSError, AttributeError):
        pass


def _threads() -> int:
    return max(1, min(2, (os.cpu_count() or 2) // 2))


class Models:
    """The speech models. sherpa_onnx is imported here only, never in the Orb itself."""

    def __init__(self) -> None:
        import sherpa_onnx
        self.so = sherpa_onnx
        d = voiceconf.root()
        ls = d / "listen"
        self.asr = sherpa_onnx.OfflineRecognizer.from_moonshine(
            preprocessor=str(ls / "preprocess.onnx"), encoder=str(ls / "encode.int8.onnx"),
            uncached_decoder=str(ls / "uncached_decode.int8.onnx"),
            cached_decoder=str(ls / "cached_decode.int8.onnx"), tokens=str(ls / "tokens.txt"),
            num_threads=_threads())
        self._tts = None
        self._lock = threading.Lock()

    def detector(self):
        so = self.so
        cfg = so.VadModelConfig()
        cfg.silero_vad.model = str(voiceconf.root() / "vad" / "silero_vad.onnx")
        cfg.silero_vad.threshold = 0.5
        cfg.silero_vad.min_silence_duration = END_SILENCE
        cfg.silero_vad.min_speech_duration = 0.2
        cfg.silero_vad.max_speech_duration = MAX_SPEECH
        cfg.silero_vad.window_size = WINDOW
        cfg.sample_rate = RATE
        return so.VoiceActivityDetector(cfg, buffer_size_in_seconds=60)

    def text(self, samples) -> str:
        st = self.asr.create_stream()
        st.accept_waveform(RATE, samples)
        self.asr.decode_stream(st)
        return st.result.text.strip()

    def tts(self):
        with self._lock:
            if self._tts is None:
                so, d = self.so, voiceconf.root() / "voices" / voiceconf.voice()
                self._tts = so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(
                    vits=so.OfflineTtsVitsModelConfig(model=str(d / "voice.onnx"), tokens=str(d / "tokens.txt"),
                                                      data_dir=str(voiceconf.root() / "espeak-ng-data")),
                    num_threads=_threads())))
            return self._tts

    def speak(self, text: str) -> tuple[int, bytes]:
        import numpy as np
        a = self.tts().generate(text)
        pcm = (np.clip(np.asarray(a.samples, "float32"), -1, 1) * 32767).astype("<i2")
        return a.sample_rate, pcm.tobytes()


class Engine:
    """say and listen go through one queue, so listening always starts after the last word is spoken.
    One thread makes the sound while another plays it: the next sentence is ready when this one ends."""

    def __init__(self, models, emit) -> None:
        self.models = models
        self._emit = emit
        self.todo: queue.Queue = queue.Queue()
        self.ready: queue.Queue = queue.Queue(maxsize=3)
        self.epoch = 0                       # raised by stop(): anything older is dropped
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None       # the recorder or player running now
        self._player: tuple[int, subprocess.Popen] | None = None
        for fn in (self._make, self._act):
            threading.Thread(target=fn, daemon=True).start()

    def put(self, msg: dict) -> None:
        self.todo.put((self.epoch, msg))

    def stop(self) -> None:
        with self._lock:
            self.epoch += 1
            if self._proc is not None:
                self._proc.kill()

    def _make(self) -> None:
        while True:
            epoch, msg = self.todo.get()
            if epoch != self.epoch:
                continue
            sound = None
            if msg["cmd"] == "say":
                try:
                    sound = self.models.speak(msg["text"])
                except Exception as exc:                       # one bad sentence mustn't end the conversation
                    print(f"future-voice: {exc!r}", file=sys.stderr)
                    continue
            self.ready.put((epoch, msg, sound))

    def _act(self) -> None:
        while True:
            epoch, msg, sound = self.ready.get()
            if epoch != self.epoch:
                continue
            try:
                if sound:
                    self._play(epoch, msg, *sound)
                elif self._finish_playing():
                    self._listen(epoch, msg)
                else:
                    self._tell(epoch, msg, "error", text=NO_SPEAKER)
            except Exception as exc:
                print(f"future-voice: {exc!r}", file=sys.stderr)
                self._tell(epoch, msg, "error", text="Something went wrong with the sound. Please try again.")

    def _tell(self, epoch: int, msg: dict, event: str, **data) -> None:
        if epoch == self.epoch:
            self._emit({"event": event, "turn": msg.get("turn"), **data})

    def _start(self, epoch: int, cmd: list[str], **kw) -> subprocess.Popen | None:
        """Start a recorder or player that stop() can end. None if stop() came first."""
        with self._lock:
            if epoch != self.epoch:
                return None
            self._proc = subprocess.Popen(cmd, stderr=subprocess.DEVNULL, preexec_fn=_die_with_parent, **kw)
            return self._proc

    def _end(self, p: subprocess.Popen, kill: bool = True) -> int:
        if kill:
            p.kill()
        code = p.wait()
        with self._lock:
            if self._proc is p:
                self._proc = None
        return code

    def _play(self, epoch: int, msg: dict, rate: int, pcm: bytes) -> None:
        """One player stays open for the whole answer, so sentences follow on without a gap."""
        if self._player is None or self._player[0] != epoch:
            try:
                p = self._start(epoch, play_command(rate), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
            except OSError:
                return self._tell(epoch, msg, "error", text=NO_SPEAKER)
            if p is None:
                return
            self._player = (epoch, p)
        p = self._player[1]
        self._tell(epoch, msg, "speaking", text=msg["text"])
        try:
            p.stdin.write(pcm + b"\0\0" * (rate // 5))         # a short breath between sentences
            p.stdin.flush()
        except OSError:                                        # stopped by the user, or the player gave up
            self._player = None
            self._end(p)
            self._tell(epoch, msg, "error", text=NO_SPEAKER)

    def _finish_playing(self) -> bool:
        """Wait until everything has been heard. False if the sound didn't work."""
        if self._player is None:
            return True
        p, self._player = self._player[1], None
        try:
            p.stdin.close()
        except OSError:
            pass
        return self._end(p, kill=False) == 0

    @staticmethod
    def _span(vad) -> tuple[int, int] | None:
        if vad.empty():
            return None
        return vad.front.start, vad.front.start + len(vad.front.samples)

    def _listen(self, epoch: int, msg: dict) -> None:
        import numpy as np
        vad = self.models.detector()
        try:
            p = self._start(epoch, record_command(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
        except OSError:
            return self._tell(epoch, msg, "error", text=NO_MIC)
        if p is None:
            return
        self._tell(epoch, msg, "listening")
        # A recorder with no microphone can sit there sending nothing, so don't wait on it for ever.
        watchdog = threading.Timer(4.0, p.kill)
        watchdog.start()
        got, peak, spoke, told, quiet_from = 0, 0.0, False, 0.0, 0
        heard: list = []                                    # this turn only, dropped when it returns
        span = None                                         # (first, last) sample of what was said
        try:
            while epoch == self.epoch:
                raw = p.stdout.read(WINDOW * 2)
                if len(raw) < WINDOW * 2:                   # recorder ended (or a test clip did)
                    vad.flush()
                    span = self._span(vad)
                    break
                watchdog.cancel()
                x = np.frombuffer(raw, "<i2").astype("float32") / 32768
                heard.append(x)
                got += WINDOW
                peak = max(peak, float(np.abs(x).max()))
                vad.accept_waveform(x)
                if vad.is_speech_detected():
                    if not spoke:
                        spoke = True
                        self._tell(epoch, msg, "hearing")
                    quiet_from = got
                if got / RATE - told >= 0.1:
                    told = got / RATE
                    self._tell(epoch, msg, "level", value=round(min(1.0, float(np.sqrt((x * x).mean())) * 8), 3))
                span = self._span(vad)
                if span:
                    break
                if got - quiet_from > START_TIMEOUT * RATE:
                    break
        finally:
            watchdog.cancel()
            self._end(p)                                    # microphone off before working out the words
        if epoch != self.epoch:
            return
        if not got:
            return self._tell(epoch, msg, "error", text=NO_MIC)
        text = ""
        if span:
            text = self.models.text(np.concatenate(heard)[max(0, span[0] - int(LEAD_IN * RATE)):span[1]])
        if any(c.isalnum() for c in text):
            self._tell(epoch, msg, "heard", text=text)
        else:
            self._tell(epoch, msg, "silence", muted=peak < MUTED)


def only_one(wait: float = 2.5):
    """Hold this PC's one place for talking (the Orb and Ultron Chat share it), or None if it stays taken.
    It is given back when this process ends, however it ends. The wait lets a conversation just stopped finish."""
    folder = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/future-voice-{os.getuid()}"
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        f = open(os.path.join(folder, "future-voice.lock"), "a")
    except OSError:
        return sys.stdin                                    # nowhere to keep it: better to talk than not
    end = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except OSError:
            if time.monotonic() >= end:
                f.close()
                return None
            time.sleep(0.1)


def serve() -> int:
    out = os.fdopen(os.dup(1), "w", buffering=1)            # keep library chatter out of the event stream
    os.dup2(2, 1)
    lock = threading.Lock()

    def emit(event: dict) -> None:
        with lock:
            try:
                out.write(json.dumps(event) + "\n")
            except OSError:
                os._exit(0)                                 # the Orb has gone

    place = only_one()                                      # before the 450 MB of models; kept until we end
    if place is None:
        emit({"event": "error", "turn": None, "text": BUSY})
        return 1
    try:
        models = Models()
    except Exception as exc:
        print(f"future-voice: {exc!r}", file=sys.stderr)
        emit({"event": "error", "turn": None, "text": "The speech files on this PC couldn't be loaded."})
        return 1
    engine = Engine(models, emit)
    emit({"event": "ready"})
    threading.Thread(target=models.tts, daemon=True).start()    # get the voice ready while the user talks
    for line in sys.stdin:
        try:
            msg = json.loads(line)
            cmd = msg["cmd"]
        except (ValueError, KeyError, TypeError):
            continue
        if cmd == "quit":
            break
        if cmd == "stop":
            engine.stop()
        elif cmd == "listen" or (cmd == "say" and str(msg.get("text", "")).strip()):
            engine.put(msg)
    engine.stop()
    out.flush()
    os._exit(0)                                             # don't wait for a sentence being made


def say_once(text: str) -> int:
    """Speak one line and finish: Control Centre's "Hear it" button."""
    rate, pcm = Models().speak(text)
    return subprocess.run(play_command(rate), input=pcm + b"\0\0" * (rate // 4)).returncode


def main() -> int:
    args = sys.argv[1:]
    if args[:1] == ["serve"]:
        return serve()
    if args[:1] == ["say"] and len(args) > 1:
        return say_once(" ".join(args[1:]))
    if args[:1] == ["status"]:
        print(f"installed: {voiceconf.installed()}\non: {voiceconf.enabled()}\nvoice: {voiceconf.voice()}\n"
              f"recorder: {shutil.which(record_command()[0]) or 'missing'}")
        return 0
    print("usage: future-voice [serve | say TEXT | status]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
