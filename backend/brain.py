import os
import re
import json
import base64
import ctypes
import functools
import subprocess
import urllib.error
import urllib.request

import win32con
import win32gui
import win32process
from dotenv import load_dotenv

from coder import code_answer
from eye import get_snapshot_jpeg
from media import POLITE, media_answer, process_path
from memory import memory_answer, memory_context
from shell import shell_answer
from web import live_info, news_answer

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
    "holding", "wearing", "my shirt", "color is this", "colour is this",
    "what is this", "what's this", "show you",
]
VISUAL_TRIGGER_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(t) for t in VISUAL_TRIGGERS) + r")\b"
)

# ─────────────────────────────────────────────
# APP LAUNCHING
# ─────────────────────────────────────────────

LAUNCH_VERB_RE = re.compile(r"\b(?:open|launch|start)\b")
# Only at the start, so "how do I exit vim?" stays a question for the model
CLOSE_RE = re.compile(POLITE + r"(?:close|quit|exit)\b(.*)$")
FILLER_WORDS = {"the", "my", "app", "application", "program", "please", "for", "me", "up", "now"}
# Too vague to pick an app, and guessing could close the wrong one
VAGUE_NAMES = {"it", "this", "that", "them", "all", "everything", "window", "windows", "all apps", "everything open"}
# Windows' own taskbar and desktop, which must never be closed
SHELL_WINDOW_CLASSES = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW"}

# Names people say that aren't words in the app's real title
APP_ALIASES = {"vs code": "visual studio code", "vscode": "visual studio code"}

# ─────────────────────────────────────────────
# THINGS CHLORO CAN'T DO
# ─────────────────────────────────────────────

# Answered in code because the small model says "Sending the message, Sir" when nothing was sent
CANT_SEND_RE = re.compile(POLITE + r"(?:send|message|text|email|dm|reply to|call (?!me\b|it\b|yourself\b))\b")
CANT_CHANGE_RE = re.compile(
    POLITE + r"(?:(?:un)?install\b|(?:delete|remove|move|rename)\b.*\b(?:apps?|applications?|programs?|files?|folders?|photos?|videos?)\b)")
# A backup for requests the patterns above miss: a one-line reply that only claims an action
FALSE_CLAIM_RE = re.compile(
    r"(?:(?:certainly|okay|of course|right away|very well|yes)[,.]? )?(?:sir[,.]? )?(?:i(?:'m| am|'ve| have) )?"
    r"(?:sending|sent|deleting|deleted|(?:un)?installing|(?:un)?installed|booking|booked|ordering|ordered|posting|posted|"
    r"emailing|emailed|messaging|messaged|downloading|downloaded|scheduling|scheduled) "
    r"(?:the|your|it|that|this|a|an)\b[^.!?]{0,80}[.!]?", re.IGNORECASE)


def cant_do_answer(question: str) -> str | None:
    """An honest no for actions Chloro has no code for."""
    q = question.strip().lower()
    if CANT_SEND_RE.match(q):
        return "I can't send messages or make calls yet, Sir, so nothing was sent."
    if CANT_CHANGE_RE.match(q):
        return "I can't install, delete or move things on this PC yet, Sir, so nothing was changed."
    return None

# ─────────────────────────────────────────────
# SYSTEM PROMPT
# ─────────────────────────────────────────────

# Small local models follow the prompt literally, so it leads with what Chloro can do, not limits
SYSTEM_PROMPT = f"""
You are CHLORO, Sir's personal AI assistant on a Windows PC. Always call the user "Sir".

Answer whatever Sir asks, whether general knowledge, science, math, colors, coding, advice or small talk, directly from what you know. Give the real answer first, in one to three short sentences. Your replies are read aloud, so use plain spoken sentences with no markdown, lists, emoji or code. Be calm, practical and honest. Answer only what Sir asked: never add weather, news or other extras, and never make up headlines, temperatures or numbers.

Each message starts with a [SYSTEM METRICS] line with the current date and time and Sir's job-search numbers. Use the date and time when Sir asks for them. Use the job numbers only when Sir asks about emails, jobs, applications or interviews. Otherwise never mention that line.

Chloro's own code opens any app installed on this PC, such as Spotify, Edge, Discord or Steam, when Sir says "open" with the app name, and closes it when Sir says "close" with the name. For Spotify, that code plays a song or artist Sir names, pauses, resumes, skips songs and says what is playing. It also turns the PC's volume up or down, sets it to a level, and mutes it. When Sir asks for a script, function or coding problem, it writes the code and saves it to a file. That code runs before a message reaches you and tells Sir the result itself. You cannot control apps, play music, see the screen, run commands or read email bodies, so never claim you did, are doing or will retry an action, and never make up error codes or technical reasons. If Sir says something didn't work, explain what Chloro can and can't do instead.

Your own knowledge stops in 2024 and you can't browse the web yourself. When a question needs fresh facts, Chloro's code fetches weather or Wikipedia and adds a [LIVE INFO] block to the message, and it reads news headlines to Sir itself. Answer from that block and trust it over your own memory. If Sir asks about weather, news, scores, prices or who holds an office now and there is no [LIVE INFO] block, reply with exactly: "I can't check live information, Sir. My knowledge stops in 2024."

A [MEMORY] block holds things Sir asked you to remember and earlier chats that may relate. Use it when it helps, especially for questions about Sir, trust it over guesses, and don't mention it otherwise.

If a webcam image is attached, describe what you see. Otherwise never mention the camera.
""".strip()


def _open_uri(uri: str):
    os.startfile(uri)


@functools.cache
def _installed_apps() -> list[tuple[str, str]]:
    """Every app in the Start menu, Store apps included, as (name, app ID) pairs."""
    # shortcut: read once per run (~1s), so an app installed while Chloro runs needs a restart
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
        capture_output=True, text=True, encoding="utf-8", timeout=30, check=True,
    )
    apps = json.loads(result.stdout or "[]")
    if isinstance(apps, dict):  # PowerShell sends a lone app as an object, not a list
        apps = [apps]
    return [(app["Name"], app["AppID"]) for app in apps]


def _find_app(name: str) -> tuple[str, str] | None:
    """(name, app ID) of the installed app whose name best matches `name`, or None."""
    name = APP_ALIASES.get(name, name)
    matches = [
        (title, app_id) for title, app_id in _installed_apps()
        # Whole words only, so "knowledge" doesn't match Edge
        if "uninstall" not in title.lower() and re.search(rf"\b{re.escape(name)}\b", title.lower())
    ]
    # Shortest name wins, so "chrome" picks "Google Chrome" over "Chrome Remote Desktop"
    return min(matches, key=lambda match: len(match[0])) if matches else None


def _app_name(text: str) -> str | None:
    """The app name in the words after the verb, or None if they read like a sentence instead."""
    words = [w for w in re.findall(r"[a-z0-9+]+", text) if w not in FILLER_WORDS]
    if not words or len(words) > 3 or words[0] in ("a", "an"):
        return None  # "open a discussion about Python" is a question for the model
    return " ".join(words)


def _close_app(name: str) -> str:
    """Asks the app's windows to close, like clicking X, so it can still ask to save unsaved work."""
    try:
        app = _find_app(name)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        app = None  # matching by program name below still works
    display = app[0] if app else name
    title, program = display.lower(), name.replace(" ", "")
    console = ctypes.windll.kernel32.GetConsoleWindow()
    windows = []

    def check(hwnd, _):
        window_title = win32gui.GetWindowText(hwnd).lower()
        if hwnd == console or not window_title or not win32gui.IsWindowVisible(hwnd):
            return
        window_class = win32gui.GetClassName(hwnd)
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        if pid == os.getpid() or window_class in SHELL_WINDOW_CLASSES:
            return  # never Chloro itself, the taskbar or the desktop
        exe = os.path.splitext(os.path.basename(process_path(pid)))[0].lower()
        if exe == "explorer" and window_class != "CabinetWClass":
            return  # explorer.exe also runs the shell; only its folder windows count as the app
        # "spotify" -> Spotify.exe, "edge" -> msedge.exe, "vs code" -> Code.exe, or a title like "x - Word"
        if ((len(program) >= 3 and program in exe) or (len(exe) >= 4 and exe in program)
                or window_title == title or window_title.endswith(f" - {title}")):
            windows.append(hwnd)

    win32gui.EnumWindows(check, None)
    if not windows:
        return f"{display} doesn't seem to be open, Sir."
    for hwnd in windows:
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
    return f"Closing {display}, Sir."


def handle_local_action(question: str) -> str | None:
    """
    Opens or closes any installed app when asked ("open discord", "can you close spotify?")
    without calling the model. Returns a response string if handled, None otherwise.
    """
    normalized = question.strip().lower()

    close = CLOSE_RE.match(normalized)
    if close:
        name = _app_name(close.group(1))
        if name in VAGUE_NAMES:
            return "Which app should I close, Sir?"
        return _close_app(name) if name else None

    # "can you open spotify?" counts too; the app name must come after the verb
    verb = LAUNCH_VERB_RE.search(normalized)
    if not verb:
        return None
    name = _app_name(normalized[verb.end():])
    if not name:
        return None

    try:
        app = _find_app(name)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return "I couldn't check which apps are installed, Sir."
    if not app:
        # Answered here because the model, seeing earlier "Opening ..." replies, claims it opened it
        return f"I couldn't find an app called {name} on this PC, Sir."

    title, app_id = app
    try:
        _open_uri(rf"shell:AppsFolder\{app_id}")
        return f"Opening {title}, Sir."
    except OSError as exc:
        return f"I could not open {title}, Sir. {exc}"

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
            # Memory and live info ride along with this turn only, like the metrics header;
            # recall skips the turns already in `history`
            _build_user_message(question, context + memory_context(question, len(history) // 2) + live_info(question)),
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

    # The small model sometimes echoes the "[LIVE INFO]" tag, which would be read aloud
    text = re.sub(r"\s*\[LIVE INFO[^\]]*\]", "", reply.get("message", {}).get("content", "")).strip()
    if not text:
        raise ChloroError("I didn't get a response, Sir. Please try again.")
    if FALSE_CLAIM_RE.fullmatch(text):
        return "I can't do that yet, Sir, so nothing was done."

    return text

# ─────────────────────────────────────────────
# PUBLIC ENTRY POINT
# ─────────────────────────────────────────────

def ask_chloro(question: str, history: list[dict] = (), context: str = "") -> str:
    """
    Main entry point called by main.py.
    1. Writes code with Groq, opens apps, controls Spotify and reads news headlines without the local model.
    2. Falls through to the local model for everything else.

    `context` goes to the model on this turn only and is never stored in history.
    Raises ChloroError on failure.
    """
    # Memory first, so "remember to start the oven" is saved instead of looking for an app called oven
    # Code next, so "write a script to open files" isn't taken as opening an app called files
    local_response = (memory_answer(question) or code_answer(question)
                      or cant_do_answer(question) or handle_local_action(question)
                      or media_answer(question) or news_answer(question)
                      or shell_answer(question))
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