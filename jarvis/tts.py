"""JARVIS's voice.

engine "edge":   Microsoft's natural Indian neural voices (needs internet; free, no key).
                 Falls back to Kokoro automatically when offline.
engine "kokoro": fully offline neural voice.
Last resort: the built-in system voice (macOS `say`, or Windows speech).
"""
import asyncio
import concurrent.futures
import logging
import os
import queue
import re
import subprocess
import sys
import threading

log = logging.getLogger("jarvis.tts")

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
SR = 24000        # online voice sample rate
FADE = SR // 100  # 10 ms fade-in
NO_WINDOW = {"creationflags": 0x08000000} if sys.platform == "win32" else {}


def _sentences(text):
    parts = re.split(r"(?<=[.!?;।])\s+", text.strip())
    out = []
    for p in parts:  # merge very short fragments so the voice flows
        if out and len(out[-1]) < 25:
            out[-1] += " " + p
        else:
            out.append(p)
    return [p for p in out if p.strip()]


def _speakable(text):
    text = re.sub(r"https?://\S+", "a link", text)
    # file paths: say just the file name ("/Users/me/Documents/cv.pdf" -> "cv.pdf")
    text = re.sub(r"(?:~|/Users/[^/\s]+)(?:/[^\s/,;]+)*/([^\s/,;]+?)(?=[\s,;।]|\.(?:\s|$)|$)", r"\1", text)
    text = re.sub(r"J\.?A\.?R\.?V\.?I\.?S\.?", "Jarvis", text)
    text = re.sub(r"[*_#`<>|{}\[\]]", "", text)
    text = re.sub(r"\s*(?:\.{3,}|…)\s*", ", ", text)  # "one sec... okay" -> short natural pause, not a long gap
    hindi = DEVANAGARI.search(text)
    text = re.sub(r"(\d)\s*%", r"\1 प्रतिशत" if hindi else r"\1 percent", text)
    if hindi:  # keep Hindi sentences Hindi so the accent doesn't switch mid-sentence
        text = re.sub(r"\bsir\b", "सर", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip().lstrip(",;: ").strip()


WIN_SAY = r"""
[Console]::InputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$want = if ($env:JARVIS_HINDI) { 'hi-IN' } else { 'en-IN' }
$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -eq $want } | Select-Object -First 1
if ($v) { $s.SelectVoice($v.VoiceInfo.Name) } else { $s.SelectVoiceByHints('Female') }
$s.Speak([Console]::In.ReadToEnd())
"""


def _windows_say(text, hindi=False):
    """Windows' own offline voice (Heera = Indian English, Kalpana = Hindi, if installed)."""
    env = dict(os.environ, JARVIS_HINDI="1" if hindi else "")
    p = subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", WIN_SAY],
                         stdin=subprocess.PIPE, env=env, **NO_WINDOW)
    p.stdin.write(text.encode("utf-8"))
    p.stdin.close()
    return p


class Speaker:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.playing = threading.Event()  # set once sound is actually coming out
        self.proc = None
        self.out = None
        self.dec = None
        self._kokoro_engine = None
        self.engine = cfg.get("engine", "kokoro")
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
        self.edge_ok = self.engine == "edge"
        if self.engine != "edge":
            self._load_kokoro()  # online voice users only load the offline voice if it's needed (saves memory)

    # ------------------------------------------------------------ online voice (smooth streaming)
    def _segments(self, text):
        """Whole piece in one go (natural flow); split only where the voice has to change."""
        if self.cfg.get("edge_voice_en") == self.cfg.get("edge_voice_hi"):
            return [(self.cfg.get("edge_voice_hi", "hi-IN-SwaraNeural"), text)]
        runs = []
        for s in re.split(r"(?<=[.!?।])\s+", text):
            voice = self.cfg["edge_voice_hi"] if DEVANAGARI.search(s) else self.cfg["edge_voice_en"]
            if runs and runs[-1][0] == voice:
                runs[-1] = (voice, runs[-1][1] + " " + s)
            else:
                runs.append((voice, s))
        return runs

    def _fetch(self, text, voice, q):
        """Download MP3 chunks from the voice service into a queue (None = done, Exception = failed)."""
        import edge_tts

        async def run():
            com = edge_tts.Communicate(text, voice, rate=self.cfg.get("edge_rate", "+6%"),
                                       pitch=self.cfg.get("edge_pitch", "+0Hz"))
            gen = com.stream()
            try:
                async for chunk in gen:
                    if self.stop_event.is_set():
                        break
                    if chunk["type"] == "audio":
                        q.put(chunk["data"])
            finally:
                await gen.aclose()  # close the connection cleanly, even when interrupted

        try:
            asyncio.run(asyncio.wait_for(run(), timeout=30))
            q.put(None)
        except Exception as e:  # noqa: BLE001
            q.put(e)

    def _start(self, text):
        """Start downloading a piece of speech right away; returns the chunk queues in play order."""
        queues = []
        for voice, seg in self._segments(text):
            q = queue.Queue()
            threading.Thread(target=self._fetch, args=(seg, voice, q), daemon=True).start()
            queues.append(q)
        return queues

    def _play_queues(self, source):
        """Play downloaded speech gaplessly through ONE audio stream. source yields chunk queues."""
        import numpy as np
        import sounddevice as sd

        played = 0
        with sd.OutputStream(samplerate=SR, channels=1, dtype="float32", latency="low") as out:
            self.out = out
            for q in source:
                if self.stop_event.is_set():
                    break
                dec = subprocess.Popen(
                    ["ffmpeg", "-loglevel", "error", "-probesize", "32", "-analyzeduration", "0",
                     "-fflags", "nobuffer", "-f", "mp3", "-i", "pipe:0", "-f", "f32le", "-ac", "1", "-ar", str(SR),
                     "pipe:1"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **NO_WINDOW)
                self.dec = dec
                error = []

                def feed(q=q, dec=dec, error=error):
                    first = True
                    try:
                        while not self.stop_event.is_set():
                            item = q.get(timeout=self.cfg.get("edge_timeout", 5) if first else 15)
                            first = False
                            if item is None:
                                break
                            if isinstance(item, Exception):
                                error.append(item)
                                break
                            dec.stdin.write(item)
                    except queue.Empty:
                        error.append(TimeoutError("voice service timed out"))
                    except (BrokenPipeError, OSError):
                        pass
                    finally:
                        try:
                            dec.stdin.close()
                        except OSError:
                            pass

                threading.Thread(target=feed, daemon=True).start()
                tail = b""
                while not self.stop_event.is_set():
                    buf = dec.stdout.read(4096)
                    if not buf:
                        break
                    buf, tail = tail + buf, b""
                    cut = len(buf) - len(buf) % 4
                    buf, tail = buf[:cut], buf[cut:]
                    pcm = np.frombuffer(buf, np.float32).copy()
                    if played == 0:  # soft fade-in: no click at the start
                        n = min(len(pcm), FADE)
                        pcm[:n] *= np.linspace(0, 1, n, dtype=np.float32)
                        self.playing.set()
                    played += len(pcm)
                    try:
                        out.write(pcm.reshape(-1, 1))
                    except sd.PortAudioError:
                        break
                dec.kill()
                self.dec = None
                if error and played == 0 and not self.stop_event.is_set():
                    raise error[0]
            if not self.stop_event.is_set():
                out.write(np.zeros((SR // 8, 1), np.float32))  # let the last word ring out
        self.out = None

    # ------------------------------------------------------------ offline voice
    def _load_kokoro(self):
        if self._kokoro_engine is None:
            model = os.path.expanduser(self.cfg["model_path"])
            voices = os.path.expanduser(self.cfg["voices_path"])
            if os.path.exists(model) and os.path.exists(voices):
                from kokoro_onnx import Kokoro
                self._kokoro_engine = Kokoro(model, voices)
        return self._kokoro_engine

    def _play_offline(self, text):
        import sounddevice as sd

        engine = self._load_kokoro()
        if not engine:
            raise RuntimeError("no offline neural voice")

        def gen(sentence):
            lang = "hi" if DEVANAGARI.search(sentence) else self.cfg.get("lang", "en-us")
            return engine.create(sentence, voice=self.cfg.get("voice", "hf_beta"),
                                 speed=self.cfg.get("speed", 1.0), lang=lang)

        sentences = _sentences(text)
        pending = self.pool.submit(gen, sentences[0])
        for i in range(len(sentences)):
            samples, sr = pending.result()
            if self.stop_event.is_set():
                break
            if i + 1 < len(sentences):  # make the next sentence while this one plays
                pending = self.pool.submit(gen, sentences[i + 1])
            self.playing.set()
            sd.play(samples, sr)
            sd.wait()

    def _play_fallback(self, text):
        try:
            self._play_offline(text)
            return
        except Exception as e:  # noqa: BLE001
            log.warning("offline neural voice failed, using macOS voice: %s", e)
        self.playing.set()
        if sys.platform == "win32":
            self.proc = _windows_say(text, hindi=bool(DEVANAGARI.search(text)))
        else:
            voice = "Lekha" if DEVANAGARI.search(text) else self.cfg.get("fallback_voice", "Tara")
            self.proc = subprocess.Popen(["say", "-v", voice, text])
        self.proc.wait()
        self.proc = None

    def _online_failed(self, e):
        log.warning("online voice unavailable (%s), using offline voice", e)
        self.edge_ok = False
        threading.Timer(60, self._retry_edge).start()  # try online again in a minute

    def _retry_edge(self):
        self.edge_ok = self.engine == "edge"

    # ------------------------------------------------------------ public
    def say(self, text):
        self.say_stream([text])

    def say_stream(self, pieces, on_text=None):
        """Speak text pieces as they arrive (e.g. sentences while the AI is still writing), as one
        continuous, gapless take. on_text(full_text_so_far) is called for each new piece."""
        self.playing.clear()
        texts, src = [], queue.Queue()
        online = self.edge_ok

        def produce():
            try:
                for piece in pieces:
                    t = _speakable(piece or "")
                    if not t:
                        continue
                    texts.append(t)
                    print(f"JARVIS: {t}", flush=True)
                    if on_text:
                        on_text(" ".join(texts))
                    src.put(t)
            finally:
                src.put(None)

        producer = threading.Thread(target=produce, daemon=True)
        producer.start()
        first = src.get()  # wait for the first piece BEFORE taking the lock (tools may still be asking questions)
        if first is None:
            return
        with self.lock:
            self.stop_event.clear()
            if online:
                def source():
                    item = first
                    while item is not None:
                        for q in self._start(item):
                            yield q
                        item = src.get()
                try:
                    self._play_queues(source())
                    return
                except Exception as e:  # noqa: BLE001 — offline or service hiccup
                    self._online_failed(e)
                    producer.join()  # speak whatever is left with the offline voice
                    if not self.stop_event.is_set():
                        self._play_fallback(" ".join(texts))
                    return
            item = first
            while item is not None and not self.stop_event.is_set():
                self._play_fallback(item)
                item = src.get()

    def stop(self):
        self.stop_event.set()
        try:
            import sounddevice as sd
            sd.stop()
            if self.out is not None:
                self.out.abort()  # cut the online voice off immediately
            if self.dec is not None:
                self.dec.kill()
        except Exception:  # noqa: BLE001
            pass
        if self.proc:
            self.proc.terminate()


if __name__ == "__main__":
    from .config import load_config

    Speaker(load_config()["tts"]).say(" ".join(sys.argv[1:]) or "Namaste sir, all systems are online.")
