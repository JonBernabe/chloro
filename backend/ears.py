import speech_recognition as sr
import queue
import re
import time

# Seconds to keep ignoring the mic after Chloro stops talking, so the
# tail of its own voice isn't picked up as a new request
SPEECH_TAIL_SECONDS = 1.5

# Speech only counts when it names Chloro, so the TV and other people aren't answered.
# shortcut: matches the transcript, so a new mishearing is ignored; add it here when you spot one
WAKE_WORD_RE = re.compile(r"\b(?:chloro|cloro|kloro|clorox|chlorine)\b", re.IGNORECASE)

voice_queue = queue.Queue()

recognizer = sr.Recognizer()
microphone = sr.Microphone()
_bg_listener_handle = None
_speaking = False
_ignore_until = 0.0


def set_speaking(active):
    """Stops Chloro hearing itself, which would otherwise loop into paid API calls."""
    global _speaking, _ignore_until
    _speaking = active
    if not active:
        _ignore_until = time.monotonic() + SPEECH_TAIL_SECONDS


def strip_wake_word(text):
    """Returns the request said with the wake word, or None if Chloro wasn't addressed."""
    match = WAKE_WORD_RE.search(text)
    if not match:
        return None
    # "Hey Chloro, stop" -> "stop"; "what time is it, Chloro?" -> "what time is it"
    request = text[match.end():].strip(" ,.!?") or text[:match.start()].strip(" ,.!?")
    return request or None


def _bg_callback(recognizer, audio):
    """Callback execution loop fired on an isolated thread whenever audio clears ambient thresholds."""
    if _speaking or time.monotonic() < _ignore_until:
        return

    try:
        text = strip_wake_word(recognizer.recognize_google(audio))
        if text:
            voice_queue.put(text)
    except sr.UnknownValueError:
        pass  
    except sr.RequestError as e:
        print(f" [EARS AUDIO SERVICE ERROR]: {e}")


def init_ears():
    """Warms up audio target thresholds and binds the background non-blocking listener."""
    global _bg_listener_handle
    if _bg_listener_handle is None:
        try:
            with microphone as source:
                recognizer.adjust_for_ambient_noise(source, duration=1)
            
            _bg_listener_handle = recognizer.listen_in_background(microphone, _bg_callback)
        except Exception as e:
            print(f"\n[EARS INIT ERROR]: Failed to latch hardware audio stream: {e}")


def listen():
    """
    Exposes a unified drop-in hook for main.py.
    Checks the background voice queue cleanly with instantaneous execution.
    """
    
    init_ears()
    
    try:
        return voice_queue.get_nowait()
    except queue.Empty:
        return None