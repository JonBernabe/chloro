## Special Note

CHLORO is a locally hosted AI assistant built on a free local model (through Ollama) and open-source AI projects. The goal of this project is to create a customizable, self-hosted AI assistant inspired by Jarvis.

The project is actively evolving, and I am always looking for ways to improve it. If you have recommendations for repositories, forks, integrations, or features that could enhance CHLORO, feel free to share them through issues or pull requests.

## Setup (Windows)

1. Create the environment and install the packages:

   ```
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```

2. Install Ollama from ollama.com/download. It runs in the background after install. Then download the model (about 3.3 GB, free, runs on your CPU):

   ```
   ollama pull gemma3:4b
   ```

3. Optional, for Gmail and Sheets: put your Google OAuth client file at `backend/credentials.json`. The first run opens a browser to sign in. Without it, Chloro still runs and logs that the sync is unavailable.

## Run

- `chloro.bat` starts the HUD and the assistant.
- For the Google briefing on its own, run `.venv\Scripts\python backend\briefing.py`.

Type at any time, or speak with "Chloro" in the sentence, for example "Chloro, what's my job status?". Speech without the wake word is ignored. Type `help` for the built-in commands, or say "Chloro, exit" to quit.

To open an app, say or type "open" and its name, for example "open discord" or "can you launch steam?". Chloro can open any app in your Start menu, Store apps included, without asking the model. "Close" plus the name ("close spotify", "can you close vs code?") closes it the way the X button does, so an app with unsaved work can still ask you to save.

For Spotify, say things like "pause", "resume playing", "next song", "go back" or "what's playing?". Say "pause", not "stop": "stop" on its own shuts Chloro down. "Play" plus a song or artist opens a Spotify search for it in front of your other windows, and you press play.

Chloro also looks things up online for free, with no accounts or API keys: "what's the news?" or "news about the typhoon" reads the latest headlines, "will it rain tomorrow?" or "weather in Tokyo" checks the forecast, and questions like "who is the current president of the Philippines?" check Wikipedia. Everyday questions skip the lookup, so they stay fast.

## Settings

Create a `.env` file in the project root (Git ignores it) to change the defaults:

| Name | Default | Purpose |
| --- | --- | --- |
| `CHLORO_MODEL` | `gemma3:4b` | Any Ollama model you have pulled. Pick one with vision if you want Chloro to see |
| `CHLORO_TIMEOUT` | `120` | Seconds to wait for the model to answer |
| `CHLORO_CITY` | none | City for "what's the weather?" when you don't name one |
| `CHLORO_COUNTRY` | `US` | Two-letter country code for top headlines, for example `PH` |

## Tests

Run these from `backend`, as separate commands:

```
..\.venv\Scripts\python -m unittest test
..\.venv\Scripts\python -m unittest test_brain
..\.venv\Scripts\python -m unittest test_web
..\.venv\Scripts\python -m unittest test_media
```
