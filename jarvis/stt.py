"""Speech-to-text with faster-whisper, fully offline after the first model download."""
import logging
import platform
import re
import sys

import numpy as np

log = logging.getLogger("jarvis.stt")

HALLUCINATIONS = {"", "you", "thank you", "thanks for watching", "thank you for watching", "bye",
                  "subtitles by the amara.org community", "uh", "um", "hmm"}


PROMPTS = {
    "en": "Jarvis, open Safari, set volume to 40, play music on Spotify, remind me at 6pm.",
    "hi": "जार्विस, क्रोम खोलो, आवाज़ बढ़ाओ, गाना चलाओ, शाम छह बजे याद दिलाना।",
}


class Transcriber:
    def __init__(self, cfg):
        self.cfg = cfg
        self._load(self._pick_device(cfg.get("device", "auto")))

    @staticmethod
    def _pick_device(device):
        """auto: Apple GPU on a Mac, NVIDIA GPU on Windows/Linux if there is one, otherwise the CPU."""
        if device != "auto":
            return device
        if sys.platform == "darwin" and platform.machine() == "arm64":
            return "mps"
        try:
            import ctranslate2
            if ctranslate2.get_cuda_device_count() > 0:
                return "cuda"
        except Exception:  # noqa: BLE001
            pass
        return "cpu"

    def _load(self, device):
        from faster_whisper import WhisperModel

        name = self.cfg.get("model", "small")
        compute = "int8" if device == "cpu" else "float16"
        try:  # use the cached model without touching the internet
            self.model = WhisperModel(name, device=device, compute_type=compute, local_files_only=True)
            list(self.model.transcribe(np.zeros(16000, np.float32), language="en")[0])  # fails here if the GPU can't
        except Exception as e:  # noqa: BLE001 — first run with a new model, or no GPU support: download / use CPU
            log.warning("speech model on %s failed (%s), using CPU", device, e)
            device = "cpu"
            self.model = WhisperModel(name, device="cpu", compute_type="int8")
        self.device = device
        self._cache_encoder()
        # warm-up (both passes) so the first real request isn't slow
        self._transcribe(np.zeros(16000, np.int16))

    def _cache_encoder(self):
        """Language detection and transcription both run Whisper's encoder on the same 30 s window.
        Remember the last result so the second pass reuses it (saves ~0.9 s per command)."""
        encode = self.model.encode
        last = {}

        def cached(features):
            f = np.asarray(features)
            hit = last.get("f")
            if hit is not None and hit.shape == f.shape and np.array_equal(hit, f):
                return last["out"]
            out = encode(features)
            last["f"], last["out"] = f.copy(), out
            return out

        self.model.encode = cached

    def _pick_language(self, audio):
        langs = self.cfg.get("languages", ["en"])
        if len(langs) == 1 or not self.model.model.is_multilingual:
            return langs[0]
        # same features (minus the last frame) the transcription pass will encode, so the cache hits
        feats = self.model.feature_extractor(audio)[..., :-1]
        _, _, all_probs = self.model.detect_language(features=feats)
        probs = dict(all_probs)
        probs["hi"] = probs.get("hi", 0) + probs.get("ur", 0)  # spoken Hindi is often detected as Urdu
        p_hi, p_en = probs.get("hi", 0), probs.get("en", 0)
        log.debug("language probs: en %.2f hi %.2f", p_en, p_hi)
        # Indian-accented English often scores a bit "Hindi": only pick Hindi when it clearly wins.
        if "hi" in langs and "en" in langs:
            return "hi" if p_hi > max(0.5, 1.5 * p_en) else "en"
        return max(langs, key=lambda lang: probs.get(lang, 0))

    def transcribe(self, audio_int16):
        try:
            return self._transcribe(audio_int16)
        except Exception as e:  # noqa: BLE001 — the experimental GPU path hiccupped: switch to CPU for good
            if self.device == "cpu":
                raise
            log.error("speech model failed on %s (%s): switching to CPU", self.device, e)
            self._load("cpu")
            return self._transcribe(audio_int16)

    def _transcribe(self, audio_int16):
        audio = audio_int16.astype(np.float32) / 32768.0
        lang = self._pick_language(audio)
        segments, _ = self.model.transcribe(
            audio, language=lang, beam_size=self.cfg.get("beam_size", 3), vad_filter=False,
            condition_on_previous_text=False, initial_prompt=PROMPTS.get(lang))
        text = " ".join(s.text for s in segments).strip()
        latin = re.sub(r"[^a-z ]", "", text.lower()).strip()
        if not text or (lang == "en" and latin in HALLUCINATIONS):
            return ""
        log.info("heard (%s): %s", lang, text)
        return text


def main():
    from .audio import Mic, record_utterance
    from .config import load_config

    cfg = load_config()
    print("Loading speech model...")
    stt = Transcriber(cfg["stt"])
    mic = Mic()
    mic.start()
    print("Speak now...")
    audio = record_utterance(mic, start_timeout=8)
    mic.stop()
    print("Heard:", stt.transcribe(audio) if audio is not None else "(nothing)")


if __name__ == "__main__":
    main()
