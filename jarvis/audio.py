"""Microphone capture + voice-activity detection (end-of-speech)."""
import collections
import queue
import time

import numpy as np
import sounddevice as sd
import webrtcvad

RATE = 16000
BLOCK = 1280          # 80 ms — the chunk size openWakeWord expects
SUB = 320             # 20 ms sub-frames for webrtcvad
BLOCK_SEC = BLOCK / RATE


class Mic:
    def __init__(self, device=None):
        self.q = queue.Queue(maxsize=500)
        self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=BLOCK,
                                     device=device, callback=self._cb)

    def _cb(self, indata, frames, t, status):
        try:
            self.q.put_nowait(indata[:, 0].copy())
        except queue.Full:
            pass

    def start(self):
        self.stream.start()

    def stop(self):
        self.stream.stop()

    def read(self, timeout=1.0):
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None

    def flush(self):
        while not self.q.empty():
            try:
                self.q.get_nowait()
            except queue.Empty:
                break


def level(block):
    """Rough 0-1 loudness of an audio block (for the orb animation)."""
    rms = float(np.sqrt(np.mean(block.astype(np.float32) ** 2)))
    return min(1.0, rms / 3000.0)


def record_utterance(mic, vad_level=2, start_timeout=6.0, silence_ms=900, max_seconds=15.0, on_block=None):
    """Wait for speech, then record until the speaker pauses. Returns int16 audio or None."""
    vad = webrtcvad.Vad(vad_level)
    pre_roll = collections.deque(maxlen=5)  # keep ~0.4 s before speech starts
    frames, started, silence, voiced = [], False, 0.0, 0
    t0 = time.time()
    while True:
        block = mic.read(timeout=1.0)
        if block is None:
            if not started and time.time() - t0 > start_timeout:
                return None
            continue
        if on_block:
            on_block(block)
        speech = sum(vad.is_speech(block[i:i + SUB].tobytes(), RATE) for i in range(0, BLOCK, SUB)) >= 2
        if not started:
            pre_roll.append(block)
            if speech:
                started, voiced = True, 1
                frames.extend(pre_roll)
            elif time.time() - t0 > start_timeout:
                return None
            continue
        frames.append(block)
        if speech:
            silence, voiced = 0.0, voiced + 1
        else:
            silence += BLOCK_SEC * 1000
        if silence >= silence_ms or len(frames) * BLOCK_SEC >= max_seconds:
            break
    if voiced < 3:  # a click or cough, not speech
        return None
    return np.concatenate(frames)
