"""Wake-word detection, two ways (both offline):

1. openWakeWord "hey_jarvis" model: instant, but trained on American voices.
2. Backup spotter: every short phrase you say is transcribed by a small Whisper model and checked
   for "Jarvis". This catches Indian accents, and lets you say "Hey Jarvis, open Chrome" in one go.
"""
import collections
import difflib
import logging
import re

import numpy as np
import webrtcvad

log = logging.getLogger("jarvis.wake")

RATE, BLOCK, SUB = 16000, 1280, 320
WAKE_RE = re.compile(
    r"(?:\b(?:hey|hay|hi|he|hello|ok|okay|oi|a)\b[\s,.!]*)?"
    r"\b(?:jarvis|jarvi|jarves|jarwis|jarvas|jervis|jarbis|jaarvis|jarviz|javis|jarris|jarvies|charvis|garvis)\b"
    r"|(?:हे\s*|हाय\s*)?(?:जार्विस|जारविस|जार्वीस|जर्विस)",
    re.I)


GREETINGS = {"hey", "hay", "hi", "he", "hello", "ok", "okay", "oi", "a", "yo"}
WORD_RE = re.compile(r"[A-Za-z]+|[\u0900-\u097F]+")


def _sounds_like_jarvis(word):
    w = word.lower()
    if WAKE_RE.fullmatch(w):
        return True
    # accents: "darvys", "jervis", "jarvish", "chaarvis"... but not "harvest", "service", "nervous"
    if not (4 <= len(w) <= 9) or w[-1] not in "szh":
        return False
    return difflib.SequenceMatcher(None, w, "jarvis").ratio() >= 0.6


def find_wake(text):
    """If 'Jarvis' is among the first 3 words, return what follows it (maybe ''), else None."""
    words = list(WORD_RE.finditer(text or ""))[:4]
    for i, m in enumerate(words):
        if i > 2:
            break
        if _sounds_like_jarvis(m.group()):
            before = [w.group().lower() for w in words[:i]]
            if all(b in GREETINGS or b in ("हे", "हाय") for b in before):
                return text[m.end():].strip(" ,.!?।")
    return None


def strip_wake(text):
    """'Hey Jarvis, open Chrome' -> 'open Chrome' (only removes it near the start)."""
    rest = find_wake(text)
    return text if rest is None else rest


class WakeWord:
    def __init__(self, cfg):
        import openwakeword
        from openwakeword.model import Model

        name = cfg.get("model", "hey_jarvis")
        try:
            openwakeword.utils.download_models([name])  # one-time; no-op once the files exist
        except Exception as e:  # noqa: BLE001 — offline after first run is fine
            log.warning("wake model download skipped: %s", e)
        self.model = Model(wakeword_models=[name], inference_framework="onnx")
        self.threshold = cfg.get("threshold", 0.4)

    def detect(self, block):
        scores = self.model.predict(block)
        score = max(scores.values()) if scores else 0.0
        if score >= self.threshold:
            log.info("wake word (score %.2f)", score)
            self.reset()
            return True
        return False

    def reset(self):
        self.model.reset()


class WakeSpotter:
    """Backup detector: transcribes short speech bursts and looks for 'Jarvis'."""

    def __init__(self, cfg):
        from faster_whisper import WhisperModel

        name = cfg.get("backup_model", "base.en")
        try:
            self.model = WhisperModel(name, device="cpu", compute_type="int8", local_files_only=True)
        except Exception:  # noqa: BLE001 — first run: download once
            self.model = WhisperModel(name, device="cpu", compute_type="int8")
        self.vad = webrtcvad.Vad(cfg.get("vad_aggressiveness", 2))
        self.max_seconds = cfg.get("backup_max_seconds", 8)
        self.reset()

    def reset(self):
        self.burst, self.silence = [], 0
        self.pre = collections.deque(maxlen=4)

    def feed(self, block):
        """Returns None (nothing), or (True, audio) when 'Jarvis' was heard. audio is the whole
        phrase if a command followed the wake word (e.g. 'Hey Jarvis, open Chrome'), else None."""
        speech = sum(self.vad.is_speech(block[i:i + SUB].tobytes(), RATE) for i in range(0, BLOCK, SUB)) >= 2
        if not self.burst:
            if speech:
                self.burst, self.silence = list(self.pre) + [block], 0
            else:
                self.pre.append(block)
            return None
        self.burst.append(block)
        self.silence = 0 if speech else self.silence + 80
        if len(self.burst) * BLOCK / RATE > self.max_seconds:
            self.reset()  # long talking (TV, conversation) — not a wake phrase
            return None
        if self.silence < 450:
            return None
        audio = np.concatenate(self.burst)
        self.reset()
        if len(audio) / RATE < 0.35:
            return None
        segs, _ = self.model.transcribe(audio.astype(np.float32) / 32768.0, language="en", beam_size=1,
                                        condition_on_previous_text=False, without_timestamps=True)
        text = " ".join(s.text for s in segs if s.no_speech_prob < 0.6).strip()
        rest = find_wake(text)
        if rest is None:
            if text:
                log.debug("spotter heard (no wake): %s", text)
            return None
        log.info("wake word via spotter: %r", text)
        return True, (audio if len(rest.split()) >= 1 else None)
