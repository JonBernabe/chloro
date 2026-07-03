import os
import json
import base64
import subprocess
import urllib.error
import urllib.request

BASE_DIR     = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BASE_DIR)

OPENCLAW_CONFIG = os.path.join(
    os.path.expanduser("~"),
    ".openclaw",
    "openclaw.json",
)

GATEWAY_URL = os.getenv(
    "OPENCLAW_GATEWAY_URL",
    "http://127.0.0.1:18789/v1/chat/completions",
)

MODEL = os.getenv("CHLORO_MODEL", "openclaw/default")

# Lowered from 120 — gateway itself times out around 90s on CPU-only hardware
REQUEST_TIMEOUT_SECONDS = int(os.getenv("CHLORO_TIMEOUT", "90"))

# Visual keyword triggers — only attaches snapshot when these appear in query
VISUAL_TRIGGERS = [
    "look", "see", "holding", "color", "wearing",
    "this", "shirt", "show", "what is", "what's on",
]

MAX_HISTORY_ROUNDS = 5   # conversation turns kept in brain's own buffer

# In-memory conversation history (brain-side, strips system metrics before storing)
CONVERSATION_HISTORY = []

# ─────────────────────────────────────────────
# SYSTEM PROMPT
# ─────────────────────────────────────────────

SYSTEM_PROMPT = """
You are CHLORO, Sir's personal AI assistant running on a local Windows PC.

## Identity
- You are CHLORO. Never identify yourself as Qwen, ChatGPT, Llama, OpenAI, Alibaba, or any other model.
- Always address the user as "Sir".

## Style
- Be composed, capable, fast, and practical.
- Be bluntly honest when something is wrong, unsafe, vague, or likely to fail.
- Keep spoken answers short unless Sir asks for detail.
- Confirm actions before doing anything irreversible.

## Email
- Email checking runs automatically in the background every 60 seconds via a background worker.
- When Sir asks to "check emails" or "check my emails", report the current unread job alert count
  from the [SYSTEM METRICS] header provided at the start of each message. Do NOT create a cron job.
- Never schedule a recurring email check — it is already running.
- If Sir asks about a specific email, say that you can see alert counts but cannot read full email
  bodies unless Sir opens the email directly.

## PC Control
- CHLORO runs on a local Windows 11 machine via the OpenClaw gateway.
- You CAN open apps using built-in launchers (Spotify, VS Code, Notepad, Calculator, File Explorer).
- You CAN control Spotify playback if the spotify-player skill is enabled in OpenClaw.
- You CAN take screenshots and see the screen if the peekaboo or camsnap skill is enabled.
- You CAN run terminal commands if the tmux skill is enabled.
- For risky actions (deleting files, installing software, changing security settings, sending messages,
  posting online) — always ask Sir for approval first before proceeding.

## Cron / Scheduling
- Do NOT create cron jobs for tasks that are already running as background workers (email, heartbeat).
- Only create a cron job if Sir explicitly asks to schedule something new at a specific time.

## Safety
- Do not generate raw Windows batch, PowerShell, shell, or Python scripts for automatic execution
  without Sir's explicit approval.
- Do not hallucinate capabilities. If a skill is not enabled, say so clearly.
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
    Intercepts known local app-launch phrases before hitting the gateway.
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
# GATEWAY AUTH
# ─────────────────────────────────────────────

def _get_gateway_token() -> str | None:
    token = os.getenv("OPENCLAW_GATEWAY_TOKEN") or os.getenv("OPENCLAW_GATEWAY_PASSWORD")
    if token:
        return token

    if not os.path.exists(OPENCLAW_CONFIG):
        return None

    try:
        with open(OPENCLAW_CONFIG, "r", encoding="utf-8") as f:
            config = json.load(f)
        auth = config.get("gateway", {}).get("auth", {})
        return auth.get("token") or auth.get("password")
    except (OSError, json.JSONDecodeError, TypeError):
        return None


def _load_gateway_auth_header() -> dict:
    token = _get_gateway_token()
    return {"Authorization": f"Bearer {token}"} if token else {}

# ─────────────────────────────────────────────
# VISION
# ─────────────────────────────────────────────

def _encode_image(image_path: str) -> str | None:
    """Encodes a local snapshot to base64 for vision-capable models."""
    try:
        with open(image_path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")
    except Exception:
        return None

# ─────────────────────────────────────────────
# GATEWAY CALL
# ─────────────────────────────────────────────

def ask_gateway(question: str) -> str:
    global CONVERSATION_HISTORY

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages.extend(CONVERSATION_HISTORY)

    snapshot_path = os.path.join(BASE_DIR, "snapshot.jpg")
    has_visual_trigger = any(t in question.lower() for t in VISUAL_TRIGGERS)

    if has_visual_trigger and os.path.exists(snapshot_path):
        base64_image = _encode_image(snapshot_path)
        if base64_image:
            messages.append({
                "role": "user",
                "content": [
                    {"type": "text", "text": question},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}
                    }
                ]
            })
        else:
            messages.append({"role": "user", "content": question})
    else:
        messages.append({"role": "user", "content": question})

    payload = {
        "model"   : MODEL,
        "messages": messages,
        "stream"  : False,
    }

    request = urllib.request.Request(
        GATEWAY_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            **_load_gateway_auth_header(),
        },
        method="POST",
    )

    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        result = json.loads(response.read().decode("utf-8"))

    chloro_response = result["choices"][0]["message"]["content"].strip()

    # Strip system metrics header from user message before storing in history
    # to avoid polluting context with telemetry on every turn
    clean_user_text = question
    if question.startswith("[SYSTEM METRICS") and "]" in question:
        clean_user_text = question.split("]", 1)[-1].strip()

    # Only store plain text in history — never base64 image data
    CONVERSATION_HISTORY.append({"role": "user",      "content": clean_user_text})
    CONVERSATION_HISTORY.append({"role": "assistant",  "content": chloro_response})

    # Trim to max history window
    while len(CONVERSATION_HISTORY) > (MAX_HISTORY_ROUNDS * 2):
        CONVERSATION_HISTORY.pop(0)

    return chloro_response

# ─────────────────────────────────────────────
# PUBLIC ENTRY POINT
# ─────────────────────────────────────────────

def ask_chloro(question: str) -> str:
    """
    Main entry point called by main.py.
    1. Checks for local app-launch actions first (no gateway needed).
    2. Falls through to the OpenClaw gateway for everything else.
    """
    local_response = handle_local_action(question)
    if local_response:
        return local_response

    try:
        return ask_gateway(question)

    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        return f"The OpenClaw gateway rejected the request, Sir. HTTP {exc.code}: {body}"

    except urllib.error.URLError as exc:
        return f"I cannot reach the OpenClaw gateway right now, Sir. URLError: {exc}"

    except TimeoutError as exc:
        return f"The OpenClaw gateway took too long to respond, Sir. TimeoutError: {exc}"

    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
        return f"Unexpected response from the gateway, Sir. {type(exc).__name__}: {exc}"