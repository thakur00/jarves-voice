# J.A.R.V.I.S. — offline voice assistant for macOS and Windows

Say **"Hey Jarvis"**, then talk. JARVIS controls your Mac or Windows laptop and answers in a natural Indian female voice.
It understands English and Hindi. Hearing, thinking and laptop control all run **locally**: no cloud AI, no API keys.
The only online part is the voice: Microsoft's free Indian neural voice (Swara), which sounds very human. Without
internet JARVIS switches automatically to an offline voice (Kokoro). Web searches, weather and news also need internet.

```
"Hey Jarvis" ──► openWakeWord ──► record until you pause ──► Whisper (speech→text)
        ──► instant command matcher (English / Hindi / Hinglish)
              └─(no match)──► Gemma 3 4B via Ollama: plans actions or just chats
        ──► run the action on your Mac ──► Swara voice speaks (Kokoro when offline)
```

## Install on macOS (one time)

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

## Windows 10/11 (x86-64 laptops)

JARVIS runs directly on Windows, because it needs your microphone, speakers and desktop. Only the AI brain
(Ollama + Gemma) runs in **Docker**. Everything you can say works the same, in English and Hindi.

**You need:** Windows 10/11 64-bit, 8 GB RAM (16 GB recommended), about 10 GB of free disk, and
[Docker Desktop](https://www.docker.com/products/docker-desktop/) (installing it sets up WSL 2; restart afterwards
and open Docker Desktop once).

1. Copy or clone this folder to the laptop, e.g. `git clone https://github.com/thakur00/jarves-voice.git`
2. Double-click **`install-windows.bat`**. It installs Python 3.12, ffmpeg and the packages, downloads the voice
   and speech models, and builds the AI brain in Docker (a one-time ~3.3 GB download; offline afterwards).
   To also start JARVIS at login, run `install-windows.bat -Autostart` instead.
3. Double-click **`jarvis.bat`**. It starts the Docker brain if needed, then JARVIS. The orb appears at the bottom right.

Brain only, by hand:

```powershell
docker compose up -d --build                                                   # CPU (any laptop)
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build   # NVIDIA GPU: much faster
docker compose down                                                            # stop it and free the memory
```

**How the Mac features map to Windows**

| Ability | Windows version |
|---|---|
| Open / close apps | Start-menu apps (desktop and Store apps); closes politely so you can still save |
| Volume, brightness | Windows audio; laptop screen brightness (most external monitors don't allow it) |
| Wi-Fi, Bluetooth, dark mode | Windows radio and theme settings (no admin needed) |
| Lock, sleep, restart, shut down | Same, with a spoken yes/no for everything except lock |
| Reminders | Windows notifications scheduled in Task Scheduler (appear even if JARVIS is closed), listed in `Documents\JARVIS Notes\Reminders.txt` |
| Notes | Text files in `Documents\JARVIS Notes` |
| Calendar | Opens the event in your calendar app (Outlook or Calendar), ready to save |
| Find / move / delete files | Windows Search index; deletes go to the Recycle Bin |
| Music | Media keys for Spotify, browsers and any player; "play <song>" searches Spotify or YouTube |
| Terminal commands | PowerShell, always asks first; destructive commands are blocked |
| Offline voice | Kokoro, then the built-in Windows voice (Heera / Kalpana if installed) |

**Troubleshooting**
- *Can't hear you:* Settings → Privacy & security → Microphone → turn on "Let desktop apps access your microphone".
- *"My thinking engine isn't running":* open Docker Desktop and wait until it says running.
- *Slow replies or the brain keeps restarting:* Docker's Linux VM (WSL 2) gets only half your RAM by default,
  and the brain needs about 4 GB of it. On an 8 GB laptop, create `C:\Users\<you>\.wslconfig` containing

  ```ini
  [wsl2]
  memory=6GB
  ```

  then run `wsl --shutdown` and reopen Docker Desktop. Close heavy apps while using JARVIS.
  Still too slow? Use the smaller brain: set `MODEL: gemma3:1b` in `docker-compose.yml` and `llm.model: "gemma3:1b"`
  in `config.yaml`, then `docker compose up -d --build` (faster, but weaker Hindi).
  An NVIDIA GPU (see above) makes replies several times faster.
- Speech-to-text uses an NVIDIA GPU automatically if there is one, otherwise the CPU (`stt.device: auto`).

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
- **Smarter brain:** with 16 GB+ RAM, try `ollama pull gemma3:12b` and set `llm.model: gemma3:12b`
  (Windows/Docker: change `MODEL` in `docker-compose.yml`, then `docker compose up -d --build`).

## Add your own ability
Add a function to any file in `jarvis/tools/` (macOS: `system.py` etc.; Windows: the `win_*.py` files):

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
jarvis/tools/       macOS: system, web_media, files, terminal, productivity
                    Windows: win_system, win_web_media, win_files, win_terminal, win_productivity
jarvis/orb.py       orb window (macOS)              jarvis/orb_win.py  orb window (Windows)
jarvis/winapi.py    Windows helpers                 docker/            the AI brain image (Windows)
```
