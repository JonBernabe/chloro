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

- `chloro.bat` starts the HUD and the assistant. The HUD shows the conversation under the orb: type in its box and press Enter or Send, or type in the console. Drag the orb to move the HUD, and right-click it to close it. The HUD also closes when Chloro shuts down.
- For the Google briefing on its own, run `.venv\Scripts\python backend\briefing.py`.

Type at any time, or speak with "Chloro" in the sentence, for example "Chloro, what's my job status?". Speech without the wake word is ignored. Type `help` for the built-in commands, or say "Chloro, exit" to quit.

To open an app, say or type "open" and its name, for example "open discord" or "can you launch steam?". Chloro can open any app in your Start menu, Store apps included, without asking the model. "Close" plus the name ("close spotify", "can you close vs code?") closes it the way the X button does, so an app with unsaved work can still ask you to save.

For Spotify, say things like "pause", "resume playing", "next song", "go back" or "what's playing?". Say "pause", not "stop": "stop" on its own shuts Chloro down. "Play" plus a song or artist opens a Spotify search for it in front of your other windows, and you press play. With Spotify Premium you can connect Chloro to Spotify (below), and then "play use somebody" or "play kings of leon" starts the music straight away.

For the PC's volume, say "volume up", "turn it down", "louder", "set volume to 30" or "mute the sound". Plain "mute" only silences Chloro's own voice.

Chloro also looks things up online for free, with no accounts or API keys: "what's the news?" or "news about the typhoon" reads the latest headlines, "will it rain tomorrow?" or "weather in Tokyo" checks the forecast, and questions like "who is the current president of the Philippines?" check Wikipedia. Everyday questions skip the lookup, so they stay fast.

## Spotify (Premium)

Connecting is free but needs Spotify Premium, because Spotify only lets apps start songs for Premium accounts. You do this once:

1. Go to developer.spotify.com/dashboard and sign in with your Spotify account.
2. Click **Create app**. Any name and description work, for example "Chloro". Accept the terms. If it asks which APIs you'll use, pick **Web API**.
3. In the app's settings, add this Redirect URI exactly, then save: `http://127.0.0.1:8888/callback`
4. Copy the app's **Client ID** into `.env`. No client secret is needed.

   ```
   SPOTIFY_CLIENT_ID=your-client-id
   ```

5. Sign in: `.venv\Scripts\python backend\spotify_api.py`. A browser opens; press **Agree**.

Spotify has to be open on one of your devices when you ask. The sign-in lasts about 6 months. When it runs out, Chloro tells you, and you run step 5 again. The sign-in token is saved in `backend/spotify_token.json`, which Git ignores.

## Memory

Chloro saves every chat to `memory/chats.jsonl` on your PC. Git ignores that folder, so your chats never reach GitHub. After a restart it picks up the last 10 exchanges, and for each question it recalls up to 3 older chats that share words with it. That's how "what kind of dog do I have?" can find something you mentioned days ago.

To teach it something for good, say "remember that my favorite band is Kings of Leon". That's sent along with every question. "What do you remember about me?" lists what you've taught it, and "forget my favorite band" removes it. To wipe everything, delete the `memory` folder while Chloro is closed. The `clear history` command only clears the current conversation.

The model itself doesn't change. This is memory, not training.

## Phone (Android)

At home your phone talks to Chloro on the PC, so it gets everything: the bigger model, opening and closing apps, and Spotify. Away from home it answers with a small model on the phone, plus news, weather and Wikipedia.

On the PC:

1. Add a password to `.env`, a long random one. Make one with `.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(16))"`.

   ```
   CHLORO_TOKEN=your-random-password
   ```

2. Restart Chloro. It prints `Phone link listening on port 18790`. The first time, Windows asks whether Python can use the network: allow **Private networks** only.

On the phone:

1. Install **Termux** and **Termux:API** from F-Droid. The Play Store versions are outdated.
2. In Termux:

   ```
   pkg install python git ollama termux-api
   pip install python-dotenv
   git clone <this repo's URL> chloro
   ```

3. Create `chloro/.env` on the phone. `PC-IP` is the PC's local address, shown by `ipconfig` on the PC.

   ```
   CHLORO_PC_URL=http://PC-IP:18790
   CHLORO_TOKEN=the same password as the PC
   CHLORO_CITY=Manila
   CHLORO_COUNTRY=PH
   ```

4. For answers away from home, start the phone's model: `ollama serve &`, then `ollama pull gemma3:1b`. A phone with 8 GB of RAM or more can use `CHLORO_PHONE_MODEL=gemma3:4b` instead.
5. Run `python chloro/phone/chloro_phone.py`, or add `--voice` to talk instead of type.

The link is plain HTTP on your home Wi-Fi, and the password keeps others on the network out. To reach the PC away from home, use a free private network such as Tailscale rather than opening the port to the internet.

## Settings

Create a `.env` file in the project root (Git ignores it) to change the defaults:

| Name | Default | Purpose |
| --- | --- | --- |
| `CHLORO_MODEL` | `gemma3:4b` | Any Ollama model you have pulled. Pick one with vision if you want Chloro to see |
| `CHLORO_TIMEOUT` | `120` | Seconds to wait for the model to answer |
| `CHLORO_CITY` | none | City for "what's the weather?" when you don't name one |
| `CHLORO_COUNTRY` | `US` | Two-letter country code for top headlines, for example `PH` |
| `CHLORO_TOKEN` | none | Password for the phone link. The link stays off without it |
| `CHLORO_PC_URL` | none | Phone only: the PC's address, for example `http://192.168.1.20:18790` |
| `CHLORO_PHONE_MODEL` | `gemma3:1b` | Phone only: the model it uses away from home |
| `SPOTIFY_CLIENT_ID` | none | Your Spotify app's Client ID, so "play" starts songs (Premium) |

## Tests

Run these from `backend`, as separate commands:

```
..\.venv\Scripts\python -m unittest test
..\.venv\Scripts\python -m unittest test_brain
..\.venv\Scripts\python -m unittest test_web
..\.venv\Scripts\python -m unittest test_media
..\.venv\Scripts\python -m unittest test_remote
..\.venv\Scripts\python -m unittest test_memory
```

And the HUD's tests, from `frontend`:

```
..\.venv\Scripts\python -m unittest test_app
```
