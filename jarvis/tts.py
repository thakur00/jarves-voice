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
import shutil
import subprocess
import sys
import threading
import time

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
        self._active = set()  # stop flags of utterances in progress
        self.edge_ok = self._edge_possible()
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
            if self.stop_event.is_set():
                out.abort()  # interrupted: cut the sound now (from this same thread)
            else:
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
            self._play_pcm(samples, sr)

    def _play_pcm(self, samples, sr):
        """Play audio in ~50 ms chunks, checking for stop between chunks (all in the calling thread)."""
        import numpy as np
        import sounddevice as sd

        samples = np.asarray(samples, np.float32).reshape(-1, 1)
        step = sr // 20
        with sd.OutputStream(samplerate=sr, channels=1, dtype="float32", latency="low") as out:
            for i in range(0, len(samples), step):
                if self.stop_event.is_set():
                    out.abort()
                    return
                out.write(samples[i:i + step])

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
        t = threading.Timer(60, self._retry_edge)  # try online again in a minute
        t.daemon = True  # never keeps JARVIS from quitting
        t.start()

    def _retry_edge(self):
        self.edge_ok = self._edge_possible()

    def _edge_possible(self):
        """The online voice needs ffmpeg to decode it; without it go straight to the offline voice."""
        if self.engine != "edge":
            return False
        if shutil.which("ffmpeg") is None:
            log.warning("ffmpeg not found: using the offline voice (install ffmpeg for the online voice)")
            return False
        return True

    # ------------------------------------------------------------ public
    def say(self, text):
        self.say_stream([text])

    def say_stream(self, pieces, on_text=None):
        """Speak text pieces as they arrive (e.g. sentences while the AI is still writing), as one
        continuous, gapless take. on_text(full_text_so_far) is called for each new piece.
        stop() cancels it at any point, including while the AI is still thinking."""
        me = threading.Event()  # this utterance's own "stop" flag: a later call can't wipe it
        self._active.add(me)
        texts, src = [], queue.Queue()
        online = self.edge_ok

        def produce():
            try:
                for piece in pieces:
                    if me.is_set():
                        break
                    t = _speakable(piece or "")
                    if not t:
                        continue
                    texts.append(t)
                    print(f"JARVIS: {t}", flush=True)
                    if on_text:
                        on_text(" ".join(texts))
                    src.put(t)
            except Exception:  # noqa: BLE001 — never die silently
                log.exception("reply failed while speaking")
            finally:
                if me.is_set() and hasattr(pieces, "close"):
                    pieces.close()  # interrupted: stop the AI writing the rest
                src.put(None)

        producer = threading.Thread(target=produce, daemon=True)
        producer.start()

        def fallback():  # offline voices, piece by piece as they're written
            i = 0
            while not me.is_set():
                if i < len(texts):
                    self._play_fallback(texts[i])
                    i += 1
                elif producer.is_alive():
                    time.sleep(0.05)
                else:
                    break

        try:
            first = src.get()  # wait for the first piece BEFORE taking the lock (tools may still be asking questions)
            if first is None or me.is_set():
                return
            with self.lock:
                if me.is_set():
                    return
                self.stop_event.clear()
                self.playing.clear()
                try:
                    if online:
                        chunks = queue.Queue()

                        def prefetch():  # start each piece's download as soon as it's written: no gaps
                            item = first
                            while item is not None and not me.is_set():
                                for q in self._start(item):
                                    chunks.put(q)
                                item = src.get()
                            chunks.put(None)

                        threading.Thread(target=prefetch, daemon=True).start()
                        try:
                            self._play_queues(iter(chunks.get, None))
                            return
                        except Exception as e:  # noqa: BLE001 — offline or service hiccup
                            self._online_failed(e)
                    fallback()
                finally:
                    self.playing.clear()
        finally:
            self._active.discard(me)
            if me.is_set():
                producer.join(timeout=3)  # let the cancelled reply close before the next one starts

    def stop(self):
        for ev in list(self._active):
            ev.set()
        self.stop_event.set()
        # The playing thread notices within ~50 ms and stops its own audio stream. Stopping a
        # stream from another thread can deadlock macOS's audio system, so we never do that here.
        try:
            if self.dec is not None:
                self.dec.kill()  # end the decoder so the playing thread isn't waiting on it
        except Exception:  # noqa: BLE001
            pass
        if self.proc:
            self.proc.terminate()


if __name__ == "__main__":
    from .config import load_config

    Speaker(load_config()["tts"]).say(" ".join(sys.argv[1:]) or "Namaste sir, all systems are online.")
