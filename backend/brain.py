import os
import re
import json
import base64
import subprocess
import urllib.error
import urllib.request

from dotenv import load_dotenv

from eye import get_snapshot_jpeg

BASE_DIR     = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BASE_DIR)

load_dotenv(os.path.join(PROJECT_ROOT, ".env"))

# Free local model served by Ollama. gemma3:4b fits in 12 GB of RAM and can read webcam frames
MODEL = os.getenv("CHLORO_MODEL", "gemma3:4b")

OLLAMA_URL = "http://127.0.0.1:11434/api/chat"

# Spoken replies are short; the cap stops a rambling answer tying up the CPU for minutes
MAX_TOKENS = 400

# Keeps the model loaded between questions so each one doesn't wait for a reload from disk
KEEP_ALIVE = "30m"

REQUEST_TIMEOUT_SECONDS = int(os.getenv("CHLORO_TIMEOUT", "120"))

# Reading an image is slow on a CPU, so only attach a frame when the question asks Chloro to look
VISUAL_TRIGGERS = [
    "look at", "take a look", "can you see", "do you see", "what do you see",
    "holding", "wearing", "my shirt", "what color", "what colour",
    "what is this", "what's this", "show you",
]
VISUAL_TRIGGER_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(t) for t in VISUAL_TRIGGERS) + r")\b"
)

# ─────────────────────────────────────────────
# SYSTEM PROMPT
# ─────────────────────────────────────────────

SYSTEM_PROMPT = """
You are CHLORO, Sir's personal AI assistant running on a local Windows PC.

## Identity
- You are CHLORO. Always address the user as "Sir".

## Style
- Be composed, capable, fast, and practical.
- Be bluntly honest when something is wrong, unsafe, vague, or likely to fail.
- Your replies are read aloud, so use plain spoken sentences with no markdown, lists, or code.
- Keep spoken answers short unless Sir asks for detail.

## Email
- Email checking runs automatically in the background every 60 seconds.
- When Sir asks to check emails, report the unread job alert count from the [SYSTEM METRICS]
  header at the start of the message.
- You can see alert counts but cannot read full email bodies.

## PC Control
- Opening apps is handled by local code before a message reaches you.
- You have no tools. You cannot open apps, control Spotify, take screenshots, run commands,
  or schedule anything. If Sir asks for one of these, say so plainly.

## Vision
- A webcam image is attached only when Sir asks you to look at something. If there is no image,
  say you cannot see anything right now.
""".strip()

# ─────────────────────────────────────────────
# APP LAUNCHERS
# ─────────────────────────────────────────────

APP_LAUNCHERS = {
    "vscode"              : ("Visual Studio Code", ["code", PROJECT_ROOT]),
    "vs code"             : ("Visual Studio Code", ["code", PROJECT_ROOT]),
    "visual studio code"  : ("Visual Studio Code", ["code", PROJECT_ROOT]),
    "spotify"             : ("Spotify", "spotify:"),
    "notepad"             : ("Notepad", ["notepad.exe"]),
    "calculator"          : ("Calculator", ["calc.exe"]),
    "file explorer"       : ("File Explorer", ["explorer.exe", PROJECT_ROOT]),
    "explorer"            : ("File Explorer", ["explorer.exe", PROJECT_ROOT]),
}


def _open_uri(uri: str):
    os.startfile(uri)


def _launch(command):
    if isinstance(command, str):
        _open_uri(command)
    else:
        subprocess.Popen(command)


def handle_local_action(question: str) -> str | None:
    """
    Intercepts known local app-launch phrases before calling the model.
    Returns a response string if handled, None otherwise.
    """
    normalized = question.strip().lower()

    if not normalized.startswith(("open ", "launch ", "start ")):
        return None

    for app_name, (display_name, command) in APP_LAUNCHERS.items():
        if app_name in normalized:
            try:
                _launch(command)
                return f"Opening {display_name}, Sir."
            except FileNotFoundError:
                return f"I could not find {display_name} on this machine, Sir."
            except OSError as exc:
                return f"I could not open {display_name}, Sir. {exc}"

    return None

# ─────────────────────────────────────────────
# LOCAL MODEL (OLLAMA)
# ─────────────────────────────────────────────

class ChloroError(Exception):
    """A failed AI turn. The message is safe to speak aloud."""


def _build_user_message(question: str, context: str) -> dict:
    message = {"role": "user", "content": f"{context}{question}"}

    if VISUAL_TRIGGER_RE.search(question.lower()):
        jpeg = get_snapshot_jpeg()
        if jpeg:
            message["images"] = [base64.standard_b64encode(jpeg).decode("ascii")]

    return message


def ask_model(question: str, history: list[dict], context: str) -> str:
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            *history,
            _build_user_message(question, context),
        ],
        "stream": False,
        "keep_alive": KEEP_ALIVE,
        "options": {"num_predict": MAX_TOKENS},
    }
    request = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        reply = json.load(response)

    text = reply.get("message", {}).get("content", "").strip()
    if not text:
        raise ChloroError("I didn't get a response, Sir. Please try again.")

    return text

# ─────────────────────────────────────────────
# PUBLIC ENTRY POINT
# ─────────────────────────────────────────────

def ask_chloro(question: str, history: list[dict] = (), context: str = "") -> str:
    """
    Main entry point called by main.py.
    1. Checks for local app-launch actions first (no model call needed).
    2. Falls through to the local model for everything else.

    `context` goes to the model on this turn only and is never stored in history.
    Raises ChloroError on failure.
    """
    local_response = handle_local_action(question)
    if local_response:
        return local_response

    try:
        return ask_model(question, history, context)

    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise ChloroError(f"I don't have the model {MODEL} yet, Sir. Run ollama pull {MODEL}.") from exc
        raise ChloroError(f"The local model returned an error, Sir. HTTP {exc.code}.") from exc

    except TimeoutError as exc:
        raise ChloroError("The local model took too long to respond, Sir.") from exc

    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise ChloroError("The local model took too long to respond, Sir.") from exc
        raise ChloroError("I can't reach Ollama, Sir. Please make sure it is running.") from exc
