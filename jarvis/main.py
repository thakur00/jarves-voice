"""JARVIS main loop: wake word -> listen -> understand -> act -> speak.

Run:  python -m jarvis.main           (voice mode)
      python -m jarvis.main --text    (type instead of talking — handy for testing)
"""
import argparse
import faulthandler
import logging
import os
import signal
import re
import subprocess
import sys
import threading
import time

from . import tools
from .brain import Brain
from .config import load_config, setup_logging
from .hindi import DEVANAGARI
from .tts import Speaker
from .ui import OrbClient
from .wake import strip_wake

log = logging.getLogger("jarvis")

CANCEL = re.compile(r"^(never ?mind|cancel|forget it|nothing|that'?s all|no thanks?|that will be all"
                    r"|rehne do|kuch nahi|bas|रहने दो|कुछ नहीं|बस)\W*$", re.I)
EXIT = re.compile(r"^(?:jarvis,? )?(shut ?down jarvis|exit|quit jarvis|goodbye jarvis|power down|go offline)\W*$", re.I)
YES = re.compile(r"\b(yes|yeah|yep|sure|ok|okay|do it|go ahead|confirm|affirmative|proceed|please do"
                 r"|haan|haa|han|theek hai|kar do|karo)\b|हाँ|हां|हा|ठीक है|कर दो|करो", re.I)
NO = re.compile(r"\b(no|don'?t|cancel|stop|nahi|mat)\b|नहीं|मत|रुको", re.I)


WIN_SOUNDS = {"Tink": "Speech On", "Pop": "Speech On", "Bottle": "Speech Off", "Morse": "Windows Navigation Start"}


def chime(sound="Tink"):
    if sys.platform == "win32":
        import winsound
        path = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Media", WIN_SOUNDS.get(sound, "Speech On") + ".wav")
        try:
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except RuntimeError:
            winsound.MessageBeep()
        return
    subprocess.Popen(["afplay", f"/System/Library/Sounds/{sound}.aiff"])


def text_mode(cfg):
    speaker = Speaker(cfg["tts"]) if "--speak" in sys.argv else None
    brain = Brain(cfg)
    if speaker:
        tools.ctx.speak = speaker.say
    print("JARVIS text mode. Type a command (Ctrl+C to quit).")
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not text:
            continue
        if EXIT.match(text):
            return
        reply = brain.handle(text)
        speaker.say(reply) if speaker else print(f"JARVIS: {reply}")


class Jarvis:
    def __init__(self, cfg):
        from .audio import Mic, level, record_utterance
        from .stt import Transcriber
        from .wake import WakeSpotter, WakeWord

        self.cfg = cfg
        self.record = record_utterance
        self.level = level
        self.orb = OrbClient(cfg.get("ui", {}).get("orb", True))
        self.orb.state("offline")
        print("Booting JARVIS... (loading voice, ears and brain)")
        self.speaker = Speaker(cfg["tts"])
        self.stt = Transcriber(cfg["stt"])
        self.wake = WakeWord(cfg["wake"])
        self.spotter = WakeSpotter({**cfg["wake"], "vad_aggressiveness": cfg["stt"]["vad_aggressiveness"]}) \
            if cfg["wake"].get("backup_spotter", True) else None
        self.brain = Brain(cfg)
        threading.Thread(target=self.brain.warm, daemon=True).start()  # load the AI while booting
        self.confirming = False
        self.mic = Mic()
        tools.ctx.speak = self.say
        tools.ctx.confirm = self.confirm
        self.title = cfg["assistant"]["user_title"]

    # ----------------------------------------------------------- helpers
    def say(self, text):
        """Blocking speech that also updates the orb (used by tools, e.g. timers)."""
        self.orb.send(state="speaking", text=text, who="jarvis")
        self.speaker.say(text)
        self.orb.state("idle")

    def listen(self, timeout=None):
        s = self.cfg["stt"]
        self.orb.state("listening")
        audio = self.record(self.mic, vad_level=s["vad_aggressiveness"],
                            start_timeout=timeout or s["start_timeout"],
                            silence_ms=s["silence_ms"], max_seconds=s["max_seconds"],
                            on_block=lambda b: self.orb.send(level=self.level(b)))
        if audio is None:
            return ""
        self.orb.state("thinking")
        t = time.time()
        text = self.stt.transcribe(audio)
        log.info("timing: speech-to-text %.1fs", time.time() - t)
        if text:
            self.orb.send(text=text, who="you")
        return text

    def speak(self, text):
        """Speak in the background; saying 'Hey Jarvis' or clicking the orb interrupts.
        Returns True if interrupted."""
        return self.speak_stream([text])

    def speak_stream(self, pieces):
        """Speak pieces as they are produced (the brain keeps writing while she talks)."""
        self.orb.clicked.clear()
        sp = self.speaker
        shown = {"speaking": False}

        def on_text(full):
            self.orb.send(state="speaking", text=full, who="jarvis")
            shown["speaking"] = True

        t = threading.Thread(target=sp.say_stream, args=(pieces, on_text), daemon=True)
        t.start()
        interrupted = False
        while t.is_alive():
            if self.confirming:  # a tool is asking yes/no: it owns the mic right now
                time.sleep(0.05)
                continue
            block = self.mic.read(timeout=0.1)
            if interrupted or not sp.playing.is_set():
                continue
            if self.orb.clicked.is_set() or (block is not None and self.wake.detect(block)):
                self.brain.cancel.set()
                sp.stop()
                interrupted = True
        t.join()
        self.orb.clicked.clear()
        self.mic.flush()
        self.wake.reset()
        return interrupted

    def confirm(self, question):
        self.confirming = True
        try:
            self.orb.send(state="speaking", text=question, who="jarvis")
            self.speaker.say(question + " Say yes to confirm.")
            self.mic.flush()
            chime("Pop")
            answer = self.listen(timeout=6)
            print(f"You: {answer}")
            self.orb.state("thinking")
            return bool(YES.search(answer)) and not NO.search(answer)
        finally:
            self.confirming = False

    # ----------------------------------------------------------- loop
    def conversation(self, first_audio=None):
        """first_audio: a phrase that already contained the command ('Hey Jarvis, open Chrome')."""
        follow_up = False
        while True:
            text = ""
            if first_audio is not None:
                self.orb.state("thinking")
                text = strip_wake(self.stt.transcribe(first_audio))
                first_audio = None
                if text:
                    self.orb.send(text=text, who="you")
            if not text:
                timeout = self.cfg["assistant"]["follow_up_seconds"] if follow_up else None
                text = strip_wake(self.listen(timeout))
            if not text:
                if not follow_up:
                    chime("Bottle")
                return
            print(f"You: {text}")
            if CANCEL.match(text.strip()):
                self.speak("ठीक है।" if DEVANAGARI.search(text) else "Okay, no problem.")
                return
            if EXIT.match(text.strip()):
                self.speak(f"Okay, signing off. Bye, {self.title}!")
                raise SystemExit(0)
            chime("Morse")
            self.orb.state("thinking")
            t0 = time.time()

            def pieces():
                reply = self.brain.respond(text)
                try:
                    for i, piece in enumerate(reply):
                        if i == 0:
                            log.info("timing: first words ready %.1fs after hearing", time.time() - t0)
                        yield piece
                except Exception:  # noqa: BLE001 — say so instead of going silent
                    log.exception("reply failed")
                    yield "माफ़ कीजिए, कुछ गड़बड़ हो गई।" if DEVANAGARI.search(text) else "Apologies, something went wrong there."
                finally:
                    reply.close()
            interrupted = self.speak_stream(pieces())
            if interrupted:
                chime()
                follow_up = False
                continue
            if not self.cfg["assistant"].get("follow_up", True):
                return
            follow_up = True

    def run(self):
        self.mic.start()
        self.speak(self.cfg["assistant"]["greeting"])
        self.orb.state("idle")
        print('\nListening for "Hey Jarvis" (or click the orb)... (Ctrl+C to quit)\n')
        try:
            while not self.orb.quit.is_set():
                block = self.mic.read(timeout=0.2)
                woke, first_audio = self.orb.clicked.is_set(), None
                if not woke and block is not None:
                    if self.wake.detect(block):
                        woke = True
                    elif self.spotter:
                        hit = self.spotter.feed(block)
                        if hit:
                            woke, first_audio = True, hit[1]
                if not woke:
                    continue
                self.orb.clicked.clear()
                if self.spotter:
                    self.spotter.reset()
                chime()
                try:
                    self.conversation(first_audio)
                except SystemExit:
                    raise
                except Exception:  # noqa: BLE001 — never let one bad request kill JARVIS
                    log.exception("conversation failed")
                    self.speak("Apologies, something went wrong there.")
                self.mic.flush()
                self.wake.reset()
                self.orb.state("idle")
                print('Listening for "Hey Jarvis"...')
            self.speak(f"Goodbye, {self.title}.")
        finally:
            self.orb.close()


def main():
    ap = argparse.ArgumentParser(description="JARVIS offline voice assistant")
    ap.add_argument("--text", action="store_true", help="type commands instead of speaking")
    ap.add_argument("--speak", action="store_true", help="in text mode, also speak replies")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    sys.stdout.reconfigure(line_buffering=True, encoding="utf-8", errors="replace")  # Hindi on Windows consoles
    setup_logging(args.verbose)
    # record a stack trace in the log if the process ever crashes hard
    crash_log = open(os.path.expanduser("~/.jarvis/logs/crash.log"), "a", encoding="utf-8")
    faulthandler.enable(file=crash_log, all_threads=True)
    for name in ("SIGTRAP", "SIGUSR1"):  # not on Windows
        if hasattr(signal, name):
            faulthandler.register(getattr(signal, name), file=crash_log, all_threads=True, chain=True)
    cfg = load_config()
    if os.environ.get("JARVIS_RESTARTED"):
        cfg["assistant"]["greeting"] = ""  # restarted after a crash: come back quietly
    if args.text:
        return text_mode(cfg)
    try:
        Jarvis(cfg).run()
    except KeyboardInterrupt:
        print("\nGoodbye.")


if __name__ == "__main__":
    main()
