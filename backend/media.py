"""
Spotify controls: search, pause, resume, skip, go back, and what's playing.
Playback uses the keyboard's media keys; the current song comes from Spotify's window title.
"""

import ctypes
import os
import re
import urllib.parse

import pywintypes
import win32con
import win32gui
import win32process

import spotify_api

VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_MENU = 0x12

POLITE = r"^(?:(?:can|could|would) you |please |hey )*"
NOW_PLAYING_RE = re.compile(r"\b(?:what(?:'s| is) playing|what song|current song|what am i listening|who sings)\b")
PLAY_RE        = re.compile(POLITE + r"play (.+)$")
# Words around the song or artist name, so "kings of leon on spotify any song" searches "kings of leon"
NOT_THE_SONG   = re.compile(r"\b(?:on|in|from) spotify\b|\bspotify\b|\bany songs?\b|\bsome (?:music|songs?)\b|^(?:a song|songs?|music) (?:by|from) ")

# A command is its trigger word plus only these filler words, so "go to the next song" and
# "resume playing" work while "what's next on my schedule" is left for the model
MUSIC_FILLER = {"the", "a", "my", "this", "it", "one", "song", "track", "music", "spotify", "on", "to", "go",
                "play", "playing", "playback", "again", "now", "please", "can", "you", "could", "would", "hey", "for", "me"}
COMMANDS = [  # checked in order, so "play the next song" skips instead of resuming
    ("next",     {"next", "skip"}),
    ("previous", {"previous", "back", "last"}),
    ("pause",    {"pause", "stop"}),
    ("resume",   {"resume", "unpause", "continue", "play"}),
]

# Spotify's window title is "Artist - Song" while playing and just "Spotify ..." while paused
PAUSED_TITLES = re.compile(r"^spotify\b", re.IGNORECASE)


def _press(key: int):
    ctypes.windll.user32.keybd_event(key, 0, 1, 0)      # KEYEVENTF_EXTENDEDKEY
    ctypes.windll.user32.keybd_event(key, 0, 1 | 2, 0)  # ... | KEYEVENTF_KEYUP


def process_path(pid: int) -> str:
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        path, size = ctypes.create_unicode_buffer(1024), ctypes.c_ulong(1024)
        ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size))
        return path.value
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def _spotify_window() -> tuple[int, str] | None:
    """(handle, title) of Spotify's main window, or None if Spotify isn't open."""
    found = []

    def check(hwnd, _):
        # Spotify's helper windows ("Default IME", "GDI+ Window") have titles too; only the main one is a Chrome window
        title = win32gui.GetWindowText(hwnd)
        if (title and win32gui.GetClassName(hwnd).startswith("Chrome_WidgetWin")
                and process_path(win32process.GetWindowThreadProcessId(hwnd)[1]).lower().endswith("\\spotify.exe")):
            found.append((hwnd, title))

    win32gui.EnumWindows(check, None)
    return found[0] if found else None


def spotify_title() -> str | None:
    """Spotify's main window title, or None if Spotify isn't open."""
    window = _spotify_window()
    return window[1] if window else None


def now_playing() -> str | None:
    """'Artist - Song' while Spotify is playing, otherwise None."""
    title = spotify_title()
    return title if title and not PAUSED_TITLES.match(title) else None

def playMusic() -> str | None:
    """Plays music on Spotify."""
    _press(VK_MEDIA_PLAY_PAUSE)
    return "Resuming, Sir."

def _show_spotify():
    """
    Brings Spotify in front. Windows stops an app that's already running from jumping in front by itself,
    so after the first search every new search was happening hidden behind Chloro's window.
    """
    window = _spotify_window()
    if not window:
        return
    hwnd = window[0]
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    # Tapping Alt first is the standard way past Windows' focus-stealing lock
    ctypes.windll.user32.keybd_event(VK_MENU, 0, 0, 0)
    ctypes.windll.user32.keybd_event(VK_MENU, 0, 2, 0)
    try:
        win32gui.SetForegroundWindow(hwnd)
    except pywintypes.error:
        pass  # the search still happened, just behind other windows


def _command(q: str) -> str | None:
    words = set(re.findall(r"[a-z]+", q))
    for name, triggers in COMMANDS:
        if words & triggers and words <= triggers | MUSIC_FILLER:
            return name
    return None


def media_answer(question: str) -> str | None:
    """Handles music requests without the model, which would claim to have played songs it can't."""
    q = re.sub(r"[?.!]+$", "", question.lower().strip())

    if NOW_PLAYING_RE.search(q):
        title = spotify_title()
        if title is None:
            return "Spotify isn't open, Sir."
        song = now_playing()
        return f"You're listening to {song}, Sir." if song else "Spotify is paused right now, Sir."

    command = _command(q)
    if command and spotify_title() is None:
        return "Spotify isn't open, Sir. Say open Spotify first."
    if command == "next":
        _press(VK_MEDIA_NEXT_TRACK)
        return "Skipping to the next song, Sir."
    if command == "previous":
        _press(VK_MEDIA_PREV_TRACK)
        return "Going back to the previous song, Sir."
    if command == "pause":
        if not now_playing():
            return "Nothing is playing on Spotify, Sir."
        _press(VK_MEDIA_PLAY_PAUSE)
        return "Paused, Sir."
    if command == "resume":
        if now_playing():
            return "Spotify is already playing, Sir."
        _press(VK_MEDIA_PLAY_PAUSE)
        return "Resuming, Sir."

    play = PLAY_RE.match(q)
    if play:
        song = re.sub(r"\s+", " ", NOT_THE_SONG.sub(" ", play.group(1))).strip()
        if not song:
            return None
        # Signed in to Spotify's API (spotify_api.py), the song starts; otherwise, or offline, a search opens
        if spotify_api.connected():
            reply = spotify_api.play(song)
            if reply:
                return reply
        try:
            os.startfile(f"spotify:search:{urllib.parse.quote(song)}")
        except OSError:
            return "I couldn't open Spotify, Sir. Is it installed?"
        _show_spotify()
        return f"I opened a Spotify search for {song}, Sir. Press play on the song you want."

    return None
