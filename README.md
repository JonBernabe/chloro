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

## Settings

Create a `.env` file in the project root (Git ignores it) to change the defaults:

| Name | Default | Purpose |
| --- | --- | --- |
| `CHLORO_MODEL` | `gemma3:4b` | Any Ollama model you have pulled. Pick one with vision if you want Chloro to see |
| `CHLORO_TIMEOUT` | `120` | Seconds to wait for the model to answer |

## Tests

Run these from `backend`, as separate commands:

```
..\.venv\Scripts\python -m unittest test
..\.venv\Scripts\python -m unittest test_brain
```
