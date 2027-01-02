import os
import sys
import time
import signal
import threading
import queue
import logging
from datetime import datetime
from collections import deque
from brain import ask_chloro, ChloroError
from ears import listen, set_speaking
from voice import speak
from eye import vision
from google_agent import get_google_services, check_job_emails, check_sheet_status
from ui_linker import set_chloro_ui_state, show_chat, close_hud, listen_for_typing
from remote import PORT as REMOTE_PORT, start_remote
from memory import announced_emails, recent_turns, save_announced_email, save_turn

# ─────────────────────────────────────────────
# CONSTANTS
# ─────────────────────────────────────────────

EMAIL_POLL_INTERVAL     = 60        
MAX_HISTORY_TURNS       = 10        
SPEAK_QUEUE_MAXSIZE     = 5         

EXIT_KEYWORDS = {"exit", "quit", "goodbye", "shutdown", "stop","kill", "terminate", "close", "bye", "farewell"}

COMMAND_MAP = {
    "status"        : "status",   
    "clear history" : "clear",     
    "mute"          : "mute",       
    "unmute"        : "unmute",    
    "help"          : "help",     
    "job status"    : "jobs",       
}

# ─────────────────────────────────────────────
# LOGGING
# ─────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("chloro.log", encoding="utf-8"),
    ]
)
log = logging.getLogger("chloro")

# ─────────────────────────────────────────────
# SHARED STATE
# ─────────────────────────────────────────────

text_input_queue  = queue.Queue()
speak_queue       = queue.Queue(maxsize=SPEAK_QUEUE_MAXSIZE)
input_ready_event = threading.Event()
shutdown_event    = threading.Event()
state_lock        = threading.Lock()

muted = False

# Starts from the last saved chats, so Chloro picks up where it left off after a restart
conversation_history = deque(recent_turns(MAX_HISTORY_TURNS), maxlen=MAX_HISTORY_TURNS * 2)

system_state = {
    "unread_job_alerts"  : 0,
    # Live data from Google Sheets — no longer hardcoded
    "active_interviews"  : [],
    "pending_followup"   : 0,
    "applied"            : 0,
    "offers"             : [],
    "rejected"           : 0,
    "total_applications" : 0,
    "all_applications"   : [],   # full list: [{company, position, status}]
    "last_sync_time"     : "Never",
}

# ─────────────────────────────────────────────
# GRACEFUL SHUTDOWN
# ─────────────────────────────────────────────

def terminate_chloro_system(reason: str = "user command"):
    log.info(f"Shutdown initiated — reason: {reason}")
    shutdown_event.set()
    _safe_speak("Shutting down. Goodbye!")
    time.sleep(1.5)
    close_hud()
    log.info("Chloro terminated cleanly.")
    sys.exit(0)


def _signal_handler(sig, frame):
    log.warning("Interrupt signal received.")
    terminate_chloro_system(reason="SIGINT/SIGTERM")


signal.signal(signal.SIGINT,  _signal_handler)
signal.signal(signal.SIGTERM, _signal_handler)

# ─────────────────────────────────────────────
# VOICE WORKER
# ─────────────────────────────────────────────

def voice_worker():
    """Dedicated thread draining the speak queue — never blocks the main loop."""
    while not shutdown_event.is_set():
        try:
            text = speak_queue.get(timeout=0.5)
            if not muted:
                set_speaking(True)
                set_chloro_ui_state("answering")
                try:
                    speak(text)
                finally:
                    set_speaking(False)
                    set_chloro_ui_state("listening")
            speak_queue.task_done()
        except queue.Empty:
            continue
        except Exception as e:
            log.error(f"Voice worker error: {e}")


def _safe_speak(text: str):
    """Non-blocking enqueue. Drops silently if queue is full."""
    show_chat("chloro", text)  # everything Chloro says also appears in the HUD's chat, even when muted
    try:
        speak_queue.put_nowait(text)
    except queue.Full:
        log.warning("Speak queue full — voice line dropped.")

# ─────────────────────────────────────────────
# KEYBOARD INPUT THREAD
# ─────────────────────────────────────────────

def queue_typed_input(text: str):
    """Typing in the console or in the HUD's chat box is handled the same way."""
    text_input_queue.put(text)
    input_ready_event.set()


def console_input_thread():
    while not shutdown_event.is_set():
        try:
            user_text = input().strip()
            if user_text:
                queue_typed_input(user_text)
        except EOFError:
            break
        except Exception as e:
            log.error(f"Input thread error: {e}")
            break

# ─────────────────────────────────────────────
# BACKGROUND SYNC WORKER (Gmail + Sheets)
# ─────────────────────────────────────────────

def email_monitor_worker():
    """
    Background worker — syncs Gmail alerts AND Google Sheets job data every 60s.
    Replaces hardcoded active_interviews with live sheet data.
    """
    log.info("Launching background Google Mail & Sheets agent...")

    try:
        gmail_srv, sheets_srv = get_google_services()
    except Exception as e:
        log.error(f"Failed initializing Google services: {e}")
        return

    announced = announced_emails()  # saved on disk, so a restart doesn't repeat old alerts

    while not shutdown_event.is_set():
        try:
            # ── Gmail scan ──────────────────────────
            notifications = check_job_emails(gmail_srv)

            # ── Sheets scan ─────────────────────────
            sheet_data = check_sheet_status(sheets_srv)

            with state_lock:
                system_state["unread_job_alerts"]  = len(notifications)
                system_state["active_interviews"]  = sheet_data["interviewing"]
                system_state["pending_followup"]   = sheet_data["pending_followup"]
                system_state["applied"]            = sheet_data["applied"]
                system_state["offers"]             = sheet_data["offers"]
                system_state["rejected"]           = sheet_data["rejected"]
                system_state["total_applications"] = sheet_data["total"]
                system_state["all_applications"]   = sheet_data["all_rows"]
                system_state["last_sync_time"]     = time.strftime("%Y-%m-%d %H:%M:%S")

            log.info(
                f"Sync complete — "
                f"{len(notifications)} email alert(s), "
                f"{sheet_data['total']} applications tracked, "
                f"{len(sheet_data['interviewing'])} interviewing."
            )

            # Announce each email once, and only when not mid-conversation; the rest wait for the next scan
            for alert in notifications:
                if alert["id"] in announced or not text_input_queue.empty():
                    continue
                sender       = alert.get("sender", "Unknown Sender")
                subject      = alert.get("subject", "No Subject")
                announcement = f"Notice Sir. You have a job alert from {sender} regarding: {subject}."
                log.info(f"[EMAIL ALERT]: {announcement}")
                _safe_speak(announcement)
                announced.add(alert["id"])
                save_announced_email(alert["id"])

        except Exception as e:
            log.warning(f"Background sync warning: {e}")

        shutdown_event.wait(timeout=EMAIL_POLL_INTERVAL)

# ─────────────────────────────────────────────
# AI CALL + HISTORY
# ─────────────────────────────────────────────

def answer_phone(query: str) -> str:
    """Answers a request from the phone script; shown here but not spoken, since Sir is on the phone."""
    print(f"\n[PHONE INPUT]: {query}")
    response = get_ai_response(query)
    print(f"\nCHLORO: {response}")
    return response


def get_ai_response(query: str) -> str:
    """Asks Chloro and records the turn. Failed turns stay out of history."""
    set_chloro_ui_state("thinking")
    try:
        response = ask_chloro(
            query,
            history=list(conversation_history),
            context=build_context_header(),
        )
    except ChloroError as e:
        log.error(f"AI error: {e.__cause__ or e}")
        return str(e)
    finally:
        # The voice worker switches the HUD to answering while the reply is spoken
        set_chloro_ui_state("listening")

    conversation_history.append({"role": "user",      "content": query})
    conversation_history.append({"role": "assistant", "content": response})
    save_turn(query, response)
    return response

# ─────────────────────────────────────────────
# COMMAND HANDLER
# ─────────────────────────────────────────────

def handle_command(cmd: str) -> bool:
    """Handles built-in commands. Returns True if handled, False if not a command."""
    global muted
    cmd_lower = cmd.lower().strip()
    matched   = COMMAND_MAP.get(cmd_lower)

    if not matched:
        return False

    if matched == "status":
        with state_lock:
            s = system_state
        interviews = ', '.join(s['active_interviews']) if s['active_interviews'] else 'None'
        status_msg = (
            f"System Status:\n"
            f"  Unread job alerts    : {s['unread_job_alerts']}\n"
            f"  Total applications   : {s['total_applications']}\n"
            f"  Interviewing         : {interviews}\n"
            f"  Pending follow-up    : {s['pending_followup']}\n"
            f"  Applied              : {s['applied']}\n"
            f"  Offers               : {len(s['offers'])}\n"
            f"  Rejected             : {s['rejected']}\n"
            f"  Last sync            : {s['last_sync_time']}\n"
            f"  Voice                : {'muted' if muted else 'active'}\n"
            f"  History turns        : {len(conversation_history) // 2}"
        )
        print(status_msg)
        _safe_speak(
            f"You have {s['unread_job_alerts']} unread job alerts "
            f"and {len(s['active_interviews'])} active interview tracks. "
            f"Last synced at {s['last_sync_time']}."
        )

    elif matched == "jobs":
        with state_lock:
            s = system_state
        print("\n── JOB APPLICATION SUMMARY ──────────────────")
        print(f"  Total tracked  : {s['total_applications']}")
        print(f"  Applied        : {s['applied']}")
        print(f"  Interviewing   : {len(s['active_interviews'])}")
        for i in s['active_interviews']:
            print(f"    → {i}")
        print(f"  Offers         : {len(s['offers'])}")
        for o in s['offers']:
            print(f"    → {o}")
        print(f"  Pending follow : {s['pending_followup']}")
        print(f"  Rejected       : {s['rejected']}")
        print("─────────────────────────────────────────────\n")

        if s['active_interviews']:
            interview_list = ", ".join(s['active_interviews'])
            _safe_speak(
                f"Sir, you currently have {len(s['active_interviews'])} active interview "
                f"tracks: {interview_list}. "
                f"Total applications tracked: {s['total_applications']}."
            )
        else:
            _safe_speak(
                f"Sir, no active interviews logged at this time. "
                f"Total applications tracked: {s['total_applications']}."
            )

    elif matched == "clear":
        conversation_history.clear()
        print("[SYSTEM]: Conversation history cleared.")
        _safe_speak("Conversation history cleared.")

    elif matched == "mute":
        muted = True
        print("[SYSTEM]: Voice muted.")

    elif matched == "unmute":
        muted = False
        print("[SYSTEM]: Voice unmuted.")
        _safe_speak("Voice restored.")

    elif matched == "help":
        help_text = (
            "Available commands:\n"
            + "\n".join(f"  {k:<20} — {v}" for k, v in {
                "status"        : "Show full system metrics",
                "job status"    : "Speak live job application summary",
                "clear history" : "Wipe conversation buffer",
                "mute"          : "Silence voice output",
                "unmute"        : "Restore voice output",
                "help"          : "Show this list",
                "exit / quit"   : "Shut down Chloro",
            }.items())
        )
        print(help_text)

    return True

# ─────────────────────────────────────────────
# GREETING
# ─────────────────────────────────────────────

def greeting():
    hour = datetime.now().hour
    if hour < 12:
        msg = "Good morning Sir! Chloro is online. How can I assist you today?"
    elif hour < 18:
        msg = "Good afternoon Sir! Chloro is online. How can I assist you today?"
    else:
        msg = "Good evening Sir! Chloro is online. How can I assist you today?"
    print(f"\nCHLORO: {msg}")
    _safe_speak(msg)

# ─────────────────────────────────────────────
# CONTEXT HEADER — injected into every AI query
# ─────────────────────────────────────────────

def build_context_header() -> str:
    """
    Builds a lightweight system metrics header injected at the front of every
    AI query so Chloro always knows your current job application state.
    """
    with state_lock:
        s = system_state

    interviews = ", ".join(s["active_interviews"]) if s["active_interviews"] else "None"
    offers     = ", ".join(s["offers"])            if s["offers"]            else "None"

    return (
        f"[SYSTEM METRICS — "
        f"Now: {datetime.now():%A %B %d %Y, %I:%M %p}, "
        f"Unread Job Emails: {s['unread_job_alerts']}, "
        f"Total Applications: {s['total_applications']}, "
        f"Interviewing: {interviews}, "
        f"Offers: {offers}, "
        f"Pending Follow-Up: {s['pending_followup']}, "
        f"Applied: {s['applied']}, "
        f"Rejected: {s['rejected']}, "
        f"Last Sync: {s['last_sync_time']}]\n"
    )

# ─────────────────────────────────────────────
# MAIN LOOP
# ─────────────────────────────────────────────

def main():
    print("=" * 50)
    print("         CHLORO HYBRID CORE INTERFACE          ")
    print("=" * 50)
    print("[SYSTEM]: Microphone streaming active...")
    print("[SYSTEM]: Console keyboard tracking active...")
    print("[SYSTEM]: Gmail + Sheets background scanner running...")
    print("[SYSTEM]: Voice worker active...")
    print("Type 'help' for available commands.")
    print("Say 'Chloro' with your request, OR type below at any time.\n")

    threading.Thread(target=console_input_thread, daemon=True).start()
    threading.Thread(target=email_monitor_worker,  daemon=True).start()
    threading.Thread(target=voice_worker,           daemon=True).start()
    threading.Thread(target=vision,                 daemon=True).start()

    # Off unless a token is set, because the phone link can open and close apps on this PC
    token = os.getenv("CHLORO_TOKEN")
    if token:
        try:
            start_remote(answer_phone, token)
            print(f"[SYSTEM]: Phone link listening on port {REMOTE_PORT}...")
        except OSError as e:
            log.error(f"Phone link could not start: {e}")

    try:
        listen_for_typing(queue_typed_input)
    except OSError as e:
        log.error(f"HUD chat box could not connect: {e}")

    greeting()

    while not shutdown_event.is_set():
        # Short wait because only typing sets the event; voice is picked up on the next poll
        input_ready_event.wait(timeout=0.1)
        query = None

        # Priority 1: Keyboard input
        if not text_input_queue.empty():
            query = text_input_queue.get()
            print(f"\n[KEYBOARD INPUT]: {query}")
            if text_input_queue.empty():
                input_ready_event.clear()

        # Priority 2: Microphone
        else:
            try:
                query = listen()
                if query:
                    print(f"\n[VOCAL INPUT]: {query}")
            except Exception as e:
                log.error(f"Mic error: {e}")
                query = None

        if not query:
            continue

        query = str(query).strip()
        if not query:
            continue
        show_chat("you", query)

        query_lower = query.lower()

        if query_lower in EXIT_KEYWORDS:
            terminate_chloro_system(reason=f'keyword "{query}"')
            break

        if handle_command(query):
            continue

        try:
            ai_response = get_ai_response(query)
            print(f"\nCHLORO: {ai_response}")
            _safe_speak(ai_response)

        except Exception as e:
            log.error(f"Unhandled AI error: {e}")
            err_msg = "I encountered an internal error. Please try again."
            print(f"\nCHLORO: {err_msg}")
            _safe_speak(err_msg)


if __name__ == "__main__":
    main()