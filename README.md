# J.A.R.V.I.S. — offline voice assistant for macOS

Say **"Hey Jarvis"**, then talk. JARVIS controls your Mac and answers in a natural Indian female voice.
It understands English and Hindi. Hearing, thinking and laptop control all run **locally**: no cloud AI, no API keys.
The only online part is the voice: Microsoft's free Indian neural voice (Swara), which sounds very human. Without
internet JARVIS switches automatically to an offline voice (Kokoro). Web searches, weather and news also need internet.

```
"Hey Jarvis" ──► openWakeWord ──► record until you pause ──► Whisper (speech→text)
        ──► instant command matcher (English / Hindi / Hinglish)
              └─(no match)──► Gemma 3 4B via Ollama: plans actions or just chats
        ──► run the action on your Mac ──► Swara voice speaks (Kokoro when offline)
```

## Install (one time)

```bash
cd ~/voice-command
./scripts/install.sh
```

## Run

```bash
./jarvis.sh              # voice mode: say "Hey Jarvis"
./jarvis.sh --text       # type commands instead (good for testing)
./jarvis.sh --text --speak
```

Start automatically at login: `./scripts/autostart.sh` (turn off: `./scripts/autostart.sh off`).

### Permissions (first run)
macOS asks for these the first time JARVIS needs them. Click **Allow/OK**. They're also in
**System Settings → Privacy & Security**:

| Permission | Needed for |
|---|---|
| Microphone | hearing you |
| Automation (System Events, Music, Spotify, Reminders, Notes, Calendar, Finder) | controlling those apps |
| Accessibility | typing text, locking the screen, brightness keys |
| Screen Recording | screenshots |

Permissions belong to the app you launch JARVIS from (Terminal, iTerm or VS Code).

## The orb
A floating, Siri-style orb sits in the bottom-right corner and shows what JARVIS is doing:

| Orb | Meaning |
|---|---|
| small blue, breathing | waiting for "Hey Jarvis" |
| cyan/purple, grows with your voice | listening |
| purple with spinning rings | thinking |
| pink/orange, pulsing | speaking |

Under the orb, a caption shows what it heard and what it's saying. **Click** the orb to talk without the wake word,
**drag** it to move it, and **right-click** it to quit. Turn it off with `ui.orb: false` in `config.yaml`.

## Hindi / हिंदी
Speak in English, Hindi or Hinglish. JARVIS detects the language and replies in the same one, in the same Indian female voice.

| Hindi | Hinglish |
|---|---|
| "क्रोम खोलो", "स्पॉटिफाई बंद करो" | "chrome kholo" |
| "आवाज़ 30 कर दो", "आवाज़ बढ़ाओ", "आवाज़ बंद करो" | "volume 40 kar do" |
| "गाना चलाओ", "गाना रोको", "अगला गाना" | |
| "वाईफाई बंद करो", "ब्लूटूथ चालू करो" | |
| "समय क्या है?", "मेरी बैटरी कितनी है?" | "battery kitni hai", "time kya hai" |
| "अरिजीत सिंह के गाने यूट्यूब पर चलाओ" | |
| "5 मिनट का टाइमर लगाओ", "कल शाम 6 बजे मम्मी को फोन करने की याद दिलाना" | |

The common Hindi commands above are instant. Other Hindi questions go to the offline AI, which is
noticeably weaker in Hindi than in English on an 8 GB Mac.

## Things to say

| Category | Examples |
|---|---|
| Apps | "open Chrome", "close Spotify", "switch to Notes" |
| System | "volume 30", "mute", "brightness up", "turn off Wi-Fi", "turn on dark mode", "lock the screen", "take a screenshot", "how much battery do I have" |
| Web & media | "search lo-fi beats on YouTube", "google flights to Goa", "open github.com", "play some Arijit Singh", "pause", "next song", "what's playing", "what's the weather", "read the news" |
| Files | "find my resume", "open my downloads folder", "create a folder called Projects", "move report.pdf to Documents", "trash old-notes.txt" |
| Terminal | "run git status in my voice-command folder", "how much space is my Downloads folder using" |
| Productivity | "remind me to call mom at 6pm", "add a meeting with Raj tomorrow at 3pm", "make a note called ideas: build a robot", "set a timer for 10 minutes", "type hello world", "what's on my clipboard" |
| Chat | "who are you", "explain black holes in one sentence" |
| Control | "never mind" / "cancel" (ends the conversation), "shut down Jarvis" (quits) |

After JARVIS answers, it keeps listening for about 5 seconds, so you can ask a follow-up without
saying "Hey Jarvis" again. Say "Hey Jarvis" while it's talking to interrupt. You can also say it all in one go: "Hey Jarvis, open Chrome".
If JARVIS ever crashes, `jarvis.sh` restarts it automatically.

## Safety
- Running terminal commands, moving or trashing files, and sleep/restart/shutdown all need you to **say "yes"** first.
- Dangerous commands (`rm -rf`, `sudo`, `dd`, disk erase, `curl | sh` and others) are always refused.
- Files go to the **Trash** (recoverable) and only inside your home folder.
- Logs stay on your Mac: `~/.jarvis/logs/jarvis.log`.

## Tuning (`config.yaml`)
- **False triggers / missed wake word:** change `wake.threshold` (0.6 is stricter, 0.4 is more sensitive).
- **Better hearing:** `stt.model: small.en` (more accurate, slower).
- **Different voice:** `tts.voice`, e.g. `bm_lewis`, `bm_daniel`, `am_michael`.
- **Voice:** `tts.edge_voice_en` / `edge_voice_hi` (e.g. `en-IN-NeerjaExpressiveNeural`), or `tts.engine: kokoro` for fully offline.
- **Speed:** JARVIS shares 8 GB of memory with your other apps. Closing heavy apps (extra browsers, Slack, WhatsApp) makes replies faster.
- **Smarter brain:** with 16 GB+ RAM, try `ollama pull gemma3:12b` and set `llm.model: gemma3:12b`.

## Add your own ability
Add a function to any file in `jarvis/tools/`:

```python
@tool("Open my daily standup doc.")
def standup():
    run(["open", "https://docs.google.com/..."])
    return "Opening your standup document."
```

The AI can use it straight away.

## Project layout
```
jarvis/main.py      main loop (wake → listen → think → speak, interrupt, follow-ups)
jarvis/wake.py      "Hey Jarvis" detector          jarvis/stt.py    Whisper speech-to-text
jarvis/audio.py     microphone + end-of-speech      jarvis/tts.py    voice
jarvis/router.py    instant regex commands          jarvis/brain.py  local LLM + tool calling
jarvis/tools/       system, web_media, files, terminal, productivity
```
