# CHLORO

**A voice assistant in the style of Jarvis that runs on your own PC and phone.** You can talk or type to it. It opens and closes apps, controls Spotify and the PC's volume, gets news, weather and Wikipedia facts, can look through your webcam, and remembers your past chats. It runs on a free local model through [Ollama](https://ollama.com), so it needs no paid API keys and your conversations stay on your computer.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Ollama](https://img.shields.io/badge/LLM-Ollama%20%C2%B7%20gemma3-000000)
![Windows](https://img.shields.io/badge/PC-Windows-0078D6?logo=windows&logoColor=white)
![Android](<https://img.shields.io/badge/Phone-Android%20(Termux)-3DDC84?logo=android&logoColor=white>)
![Tests](https://img.shields.io/badge/tests-unittest-brightgreen)

<!-- Add a screenshot or GIF of the HUD here, e.g.:
![Chloro HUD](docs/hud.png)
-->

---

## Highlights

- **Local model.** Answers come from `gemma3:4b` running on your CPU through Ollama. There's no OpenAI or Anthropic bill, and chats are kept on your own machine.
- **Commands skip the model.** "Open Discord", "next song" or "volume to 30" are handled by Chloro's own code before the model is ever asked, so they happen instantly and the model can't misunderstand them.
- **Voice with a wake word.** It only answers speech that includes "Chloro", so the TV doesn't set it off. It also ignores the mic while it's talking, so it never hears itself and replies to its own voice.
- **Memory that lasts.** Every chat is saved locally. After a restart it picks up the last 10 exchanges, and it pulls in older chats that share words with your question. You can also teach it lasting facts ("remember that…").
- **Live info without accounts.** News comes from Google News RSS, weather from Open-Meteo and facts from Wikipedia. These are only fetched when a question needs them.
- **Vision.** Ask Chloro to look and it sends the latest webcam frame to the model.
- **Phone client.** At home, an Android phone (Termux) sends questions to the PC over Wi-Fi with a token. Away from home it falls back to a smaller model running on the phone.
- **Job-hunt briefing.** It checks Gmail for recruiter replies (filtering out promos and automated alerts), reads a Google Sheet that tracks job applications, and tells you what's new.

## Architecture

```mermaid
flowchart LR
    subgraph Inputs
        MIC["🎤 Mic<br/>ears.py<br/>(wake word)"]
        HUD["🖥️ HUD<br/>frontend/app.py<br/>(Tkinter orb + chat)"]
        CON["⌨️ Console"]
        PHONE["📱 Phone<br/>chloro_phone.py"]
    end

    MAIN["main.py<br/>input loop · history · threads"]

    subgraph Brain["brain.py — ask_chloro()"]
        direction TB
        MEM["memory.py<br/>remember / forget"]
        APPS["App launcher<br/>open / close"]
        MEDIA["media.py + spotify_api.py<br/>Spotify · volume"]
        NEWS["web.py<br/>news"]
        LLM["Ollama · gemma3:4b<br/>+ memory recall<br/>+ live info<br/>+ webcam frame"]
        MEM --> APPS --> MEDIA --> NEWS --> LLM
    end

    VOICE["🔊 voice.py<br/>Piper TTS"]
    GOOGLE["google_agent.py<br/>Gmail + Sheets"]

    MIC --> MAIN
    CON --> MAIN
    HUD -- "TCP 127.0.0.1:18789" --> MAIN
    PHONE -- "HTTP :18790 + token" --> MAIN
    MAIN --> Brain
    Brain --> MAIN
    MAIN --> VOICE
    MAIN -- "TCP 127.0.0.1:18788" --> HUD
    GOOGLE -. "background thread" .-> MAIN
```

**How a request is handled:** `ask_chloro()` tries the cheap, predictable handlers first: memory commands, then apps, then Spotify and volume, then news. The first one that recognizes the request answers it. Only if none of them match does the question go to the model. The model gets the system prompt, the recent conversation, related memories and live info (weather or Wikipedia) when the question needs them, and a webcam snapshot when you ask it to look.

**Threads:** `main.py` runs the console reader, the voice worker (a queue, so speaking never blocks listening), the Gmail/Sheets monitor and the webcam on separate background threads. The main loop handles typed input first, then voice.

## Design decisions

| Decision                                                    | Why                                                                                                                                                                                                               |
| ----------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Handle commands in code before the model                    | A 4B model is slow on a CPU and sometimes claims it did things it can't do. Code answers instantly and always behaves the same way. The system prompt also tells the model never to claim it performed an action. |
| Wake word plus a mic guard after speaking                   | Without them, Chloro answers the TV and its own voice in an endless loop.                                                                                                                                         |
| Memory in a JSONL file, matched by shared words             | It's easy to inspect and delete, and a crash halfway through a write only loses one line. Shared-word matching works fine up to thousands of chats, and embeddings are the next step after that.                  |
| Phone link uses a token compared with `hmac.compare_digest` | Anyone on the Wi-Fi could reach that port, and it can open and close apps on the PC. The link stays off unless `CHLORO_TOKEN` is set.                                                                             |
| HUD sockets bind to `127.0.0.1` only                        | Nothing else on the network can type into Chloro.                                                                                                                                                                 |
| Free, keyless data sources                                  | Anyone can clone it and run it without signing up for anything.                                                                                                                                                   |

## Tech stack

| Area            | Tools                                                                                           |
| --------------- | ----------------------------------------------------------------------------------------------- |
| Language model  | Ollama (`gemma3:4b` on PC, `gemma3:1b` on phone)                                                |
| Speech in / out | SpeechRecognition + PyAudio / Piper TTS (`en_US-amy-medium`) + pygame                           |
| Vision          | OpenCV                                                                                          |
| HUD             | Tkinter, talking to the backend over local TCP sockets                                          |
| Windows control | pywin32 (windows, processes, media keys)                                                        |
| Integrations    | Spotify Web API (OAuth PKCE), Gmail + Google Sheets API, Google News RSS, Open-Meteo, Wikipedia |
| Phone           | Termux + Termux:API                                                                             |
| Tests           | `unittest`                                                                                      |

## Project structure

```
chloro/
├── chloro.bat            # starts the HUD and the backend
├── backend/
│   ├── main.py           # input loop, conversation history, background threads, commands
│   ├── brain.py          # request routing, app launcher, Ollama call
│   ├── memory.py         # chat log, recall, remembered facts
│   ├── media.py          # Spotify window control, PC volume
│   ├── spotify_api.py    # Spotify Web API sign-in and playback (Premium)
│   ├── web.py            # news, weather, Wikipedia
│   ├── ears.py           # microphone + wake word
│   ├── voice.py          # Piper text-to-speech
│   ├── eye.py            # webcam frames
│   ├── remote.py         # HTTP endpoint for the phone
│   ├── ui_linker.py      # socket link to the HUD
│   ├── google_agent.py   # Gmail + Sheets job tracking
│   ├── briefing.py       # standalone Google briefing
│   └── test_*.py         # unit tests
├── frontend/
│   └── app.py            # HUD: animated orb + chat panel
└── phone/
    └── chloro_phone.py   # Android client (PC link + offline fallback)
```

## Getting started (Windows)

**Requirements:** Python 3.10+, about 12 GB of RAM for `gemma3:4b`, and a microphone (optional, since you can type instead).

```bash
git clone https://github.com/JonBernabe/chloro.git
cd chloro
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

Install [Ollama](https://ollama.com/download) (it runs in the background), then download the model. It's about 3.3 GB and free:

```bash
ollama pull gemma3:4b
```

Run it:

```bash
chloro.bat
```

This opens the HUD and the assistant. Type in the HUD's box or the console, or say something with "Chloro" in it. Type `help` for the built-in commands. Drag the orb to move it, and right-click it to close it.

**Optional:** put a Google OAuth client file at `backend/credentials.json` to turn on Gmail and Sheets. A browser opens to sign in the first time. Without the file, Chloro still runs and just logs that the sync is unavailable.

## Things to try

| Say or type                                         | What happens                                                                                                                       |
| --------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| "Chloro, open discord" / "close vs code"            | Opens any app in your Start menu (Store apps included). Closing works like the X button, so unsaved work can still ask you to save |
| "Pause" · "next song" · "what's playing?"           | Spotify control. Say **pause**, not "stop", because "stop" on its own shuts Chloro down                                            |
| "Play kings of leon"                                | Starts the music right away with Premium (see below). Without it, Chloro opens a Spotify search for it                             |
| "Volume up" · "set volume to 30" · "mute the sound" | PC volume. Plain "mute" only silences Chloro's own voice                                                                           |
| "What's the news?" · "news about the typhoon"       | Latest headlines                                                                                                                   |
| "Will it rain tomorrow?" · "weather in Tokyo"       | Forecast                                                                                                                           |
| "Who is the current president of the Philippines?"  | Wikipedia lookup                                                                                                                   |
| "Remember that my dog is named Max"                 | Saved for good. "What do you remember about me?" lists the facts and "forget my dog" removes one                                   |
| "Chloro, exit"                                      | Shuts down                                                                                                                         |

## Spotify (Premium)

Spotify only lets apps start songs for Premium accounts. You set this up once, and it's free:

1. Create an app at [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard). Any name works. If it asks which API, choose **Web API**.
2. Add this Redirect URI exactly: `http://127.0.0.1:8888/callback`
3. Put the **Client ID** in `.env` (no client secret is needed):
   ```
   SPOTIFY_CLIENT_ID=your-client-id
   ```
4. Sign in with `.venv\Scripts\python backend\spotify_api.py` and press **Agree**.

Spotify has to be open on one of your devices. The sign-in lasts about 6 months, and Chloro tells you when to repeat step 4. The token is saved in `backend/spotify_token.json`, which Git ignores.

## Phone (Android)

At home, the phone sends your questions to the PC, so it can do everything the PC can. Away from home it answers with a small model on the phone, plus news, weather and Wikipedia.

**On the PC:** add a long random password to `.env` and restart Chloro. It prints `Phone link listening on port 18790`. If Windows asks, allow Python on **Private networks** only.

```bash
.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(16))"
```

```
CHLORO_TOKEN=your-random-password
```

**On the phone:** install **Termux** and **Termux:API** from F-Droid (the Play Store versions are outdated). Then:

```bash
pkg install python git ollama termux-api
pip install python-dotenv
git clone https://github.com/JonBernabe/chloro.git
```

Create `chloro/.env` on the phone (`PC-IP` comes from running `ipconfig` on the PC):

```
CHLORO_PC_URL=http://PC-IP:18790
CHLORO_TOKEN=the same password as the PC
CHLORO_CITY=Manila
CHLORO_COUNTRY=PH
```

For answers away from home, run `ollama serve &`, then `ollama pull gemma3:1b`. Phones with 8 GB of RAM or more can set `CHLORO_PHONE_MODEL=gemma3:4b`. Start the client with `python chloro/phone/chloro_phone.py`, and add `--voice` if you want to talk instead of type.

> The link is plain HTTP on your home Wi-Fi, protected by the token. To reach the PC from outside, use a private network such as Tailscale rather than opening the port to the internet.

## Memory

Chats are saved to `memory/chats.jsonl` and facts to `memory/facts.txt`. Git ignores the whole `memory/` folder. To wipe everything, delete that folder while Chloro is closed. The `clear history` command only clears the current conversation.

The model itself never changes. This is memory, not training.

## Settings

Put these in a `.env` file in the project root (Git ignores it):

| Name                 | Default     | Purpose                                                                          |
| -------------------- | ----------- | -------------------------------------------------------------------------------- |
| `CHLORO_MODEL`       | `gemma3:4b` | Any Ollama model you've pulled. Choose one with vision if you want Chloro to see |
| `CHLORO_TIMEOUT`     | `120`       | Seconds to wait for the model to answer                                          |
| `CHLORO_CITY`        | none        | Default city for weather                                                         |
| `CHLORO_COUNTRY`     | `US`        | Two-letter code for top headlines, e.g. `PH`                                     |
| `CHLORO_TOKEN`       | none        | Password for the phone link. The link is off without it                          |
| `CHLORO_PC_URL`      | none        | Phone only: the PC's address, e.g. `http://192.168.1.20:18790`                   |
| `CHLORO_PHONE_MODEL` | `gemma3:1b` | Phone only: the model it uses away from home                                     |
| `SPOTIFY_CLIENT_ID`  | none        | Lets "play" start songs (Premium)                                                |

## Tests

From `backend` (run each as its own command):

```bash
..\.venv\Scripts\python -m unittest test
..\.venv\Scripts\python -m unittest test_brain
..\.venv\Scripts\python -m unittest test_web
..\.venv\Scripts\python -m unittest test_media
..\.venv\Scripts\python -m unittest test_remote
..\.venv\Scripts\python -m unittest test_memory
```

From `frontend`:

```bash
..\.venv\Scripts\python -m unittest test_app
```

## Limitations

- The PC side only runs on Windows, because app control and media keys use pywin32.
- Turning speech into text uses Google's free web speech service through SpeechRecognition, so voice input needs an internet connection. Typing works offline.
- A 4B model on a CPU takes a few seconds per answer. Commands are instant because they skip the model.

## Roadmap

- [ ] **A body:** an Arduino sensor kit so Chloro can sense and react to the room
- [ ] Recall memories by meaning (embeddings) instead of shared words
- [ ] Turn speech into text offline (e.g. Whisper) so it can run with no internet at all

## Contributing

Chloro is a personal project that keeps evolving. If you know a repo, integration or feature that would make it better, open an issue or a pull request.

---

Built by [Jon Bernabe](https://github.com/JonBernabe).
