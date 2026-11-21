"""
Chloro on Android, run in Termux.
At home it asks the PC's Chloro over Wi-Fi, which also opens apps and controls Spotify on the PC.
Away from home it answers with a small model on the phone. Setup: README, "Phone".
Usage: python phone/chloro_phone.py            type to Chloro
       python phone/chloro_phone.py --voice    talk to Chloro (needs the Termux:API app)
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(ROOT, ".env"))

from web import live_info, news_answer  # noqa: E402  (plain Python, so it runs on Android unchanged)

PC_URL = os.getenv("CHLORO_PC_URL", "")           # e.g. http://192.168.1.20:18790
TOKEN = os.getenv("CHLORO_TOKEN", "")
MODEL = os.getenv("CHLORO_PHONE_MODEL", "gemma3:1b")
OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
TIMEOUT_SECONDS = 120

SYSTEM_PROMPT = (
    'You are CHLORO, Sir\'s personal AI assistant, running on Sir\'s phone. Always call the user "Sir". '
    "Answer directly in one to three short spoken sentences, with no markdown, lists or emoji. "
    "When the message has a [LIVE INFO] block, answer from it and trust it over your memory. "
    "From the phone you can't open apps or control the PC or Spotify: if asked, say that works "
    "when Sir is home on the same Wi-Fi as the PC. Never claim you did an action."
)

history = []


def pc_reachable() -> bool:
    """A quick check, so a phone away from home doesn't wait two minutes on the PC's home address."""
    address = urllib.parse.urlsplit(PC_URL)
    if not (address.hostname and address.port and TOKEN):
        return False
    try:
        socket.create_connection((address.hostname, address.port), timeout=2).close()
        return True
    except OSError:
        return False


def ask_pc(text: str) -> str:
    request = urllib.request.Request(
        f"{PC_URL}/ask", data=json.dumps({"text": text}).encode(),
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return json.load(response)["reply"]


def ask_phone(text: str) -> str:
    news = news_answer(text)
    if news:
        return news
    payload = {
        "model": MODEL, "stream": False, "keep_alive": "10m", "options": {"num_predict": 300},
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}, *history,
                     {"role": "user", "content": live_info(text) + text}],
    }
    request = urllib.request.Request(OLLAMA_URL, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            reply = json.load(response).get("message", {}).get("content", "").strip()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return f"The phone doesn't have {MODEL} yet, Sir. Run ollama pull {MODEL} in Termux."
        return f"The phone's model returned an error, Sir. HTTP {exc.code}."
    except OSError:
        return "I can't reach the PC or the phone's model, Sir. Start it with ollama serve in Termux."
    if reply:
        history.extend([{"role": "user", "content": text}, {"role": "assistant", "content": reply}])
        del history[:-20]  # the last 10 turns, like the PC
    return reply or "I didn't get a response, Sir."


def answer(text: str) -> str:
    if pc_reachable():
        try:
            return ask_pc(text)
        except (OSError, ValueError, KeyError):
            pass  # the PC went away mid-request; the phone can still answer
    return ask_phone(text)


def listen() -> str:
    return subprocess.run(["termux-speech-to-text"], capture_output=True, text=True).stdout.strip()


def speak(text: str):
    if shutil.which("termux-tts-speak"):
        subprocess.run(["termux-tts-speak", text])


def main():
    voice = "--voice" in sys.argv
    where = "your PC" if pc_reachable() else f"this phone ({MODEL})"
    print(f"Chloro is answering from {where}. {'Speak' if voice else 'Type'} to Chloro; say or type exit to quit.")
    while True:
        try:
            text = listen() if voice else input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text.lower() in {"exit", "quit", "bye"}:
            break
        reply = answer(text)
        print(f"CHLORO: {reply}")
        speak(reply)


if __name__ == "__main__":
    main()
