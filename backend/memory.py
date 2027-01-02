"""
Chloro's long-term memory, kept only on this PC (the memory folder is git-ignored).
Every chat turn is saved, the last few come back after a restart, related old chats are recalled
by shared words, and "remember that ..." stores facts that go along with every question.
The model itself never changes: this is memory, not training.
"""

import json
import os
import re
import time

MEMORY_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "memory")
CHATS = os.path.join(MEMORY_DIR, "chats.jsonl")
FACTS = os.path.join(MEMORY_DIR, "facts.txt")
ANNOUNCED = os.path.join(MEMORY_DIR, "announced_emails.txt")

POLITE = r"^(?:(?:can|could|would) you |please |hey )*"
REMEMBER_RE = re.compile(POLITE + r"remember (?:that )?(.+?)[.!]*$", re.IGNORECASE)
FORGET_RE = re.compile(POLITE + r"forget (?:that |about )?(.+?)[.!]*$", re.IGNORECASE)
LIST_FACTS_RE = re.compile(r"\bwhat do you (?:remember|know) about me\b")
# "remember when we talked about Spotify?" is a question, not a fact to store
QUESTION_WORDS = ("when", "what", "who", "where", "why", "how", "if", "the time")

STOP_WORDS = {"the", "a", "an", "and", "or", "is", "are", "was", "were", "be", "to", "of", "in", "on", "at",
              "for", "it", "this", "that", "what", "who", "how", "do", "does", "did", "you", "your", "i", "me",
              "my", "sir", "chloro", "can", "could", "would", "please", "with", "about", "s", "have", "has"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP_WORDS and len(w) > 2}


def _turns() -> list[dict]:
    try:
        with open(CHATS, encoding="utf-8") as f:
            lines = f.readlines()
    except FileNotFoundError:
        return []
    turns = []
    for line in lines:
        try:
            turns.append(json.loads(line))
        except ValueError:
            continue  # a line cut short by a crash mid-write
    return turns


def _facts() -> list[str]:
    try:
        with open(FACTS, encoding="utf-8") as f:
            return [line.strip() for line in f if line.strip()]
    except FileNotFoundError:
        return []


def save_turn(question: str, answer: str):
    """Appends one exchange to the chat log. A full disk loses the memory, never the reply."""
    try:
        os.makedirs(MEMORY_DIR, exist_ok=True)
        with open(CHATS, "a", encoding="utf-8") as f:
            # Each record starts a new line, so one cut short by a crash can't swallow the next
            f.write("\n" + json.dumps({"time": time.strftime("%Y-%m-%d %H:%M"), "user": question, "chloro": answer},
                                      ensure_ascii=False))
    except OSError:
        pass


def announced_emails() -> set[str]:
    """IDs of the job emails Chloro has already told Sir about."""
    try:
        with open(ANNOUNCED, encoding="utf-8") as f:
            return set(f.read().split())
    except OSError:
        return set()


def save_announced_email(email_id: str):
    try:
        os.makedirs(MEMORY_DIR, exist_ok=True)
        with open(ANNOUNCED, "a", encoding="utf-8") as f:
            f.write(email_id + "\n")
    except OSError:
        pass


def recent_turns(count: int) -> list[dict]:
    """The last `count` exchanges as chat messages, so Chloro picks up where it left off after a restart."""
    messages = []
    for turn in _turns()[-count:] if count else []:
        messages += [{"role": "user", "content": turn["user"]}, {"role": "assistant", "content": turn["chloro"]}]
    return messages


def recall(question: str, skip_last: int = 0, limit: int = 3) -> list[dict]:
    """
    Old exchanges sharing the most words with the question, oldest first.
    `skip_last` leaves out the turns already in the live conversation.
    shortcut: reads and scores the whole log each time; fine for thousands of turns, use embeddings beyond that
    """
    wanted = _words(question)
    if not wanted:
        return []
    turns = _turns()
    older = turns[:len(turns) - skip_last] if skip_last else turns
    # Two shared words, or the only one the question has, so one common word doesn't drag in noise
    needed = min(2, len(wanted))
    scored = [(len(wanted & _words(f"{t['user']} {t['chloro']}")), i, t) for i, t in enumerate(older)]
    best = sorted((s for s in scored if s[0] >= needed), reverse=True)[:limit]  # ties go to the newest
    return [t for _, _, t in sorted(best, key=lambda s: s[1])]


def _short(text: str, limit: int = 160) -> str:
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "..."


def memory_context(question: str, skip_last: int = 0) -> str:
    """Remembered facts and related old chats as a block for the model; "" when there are none."""
    parts = []
    # shortcut: every fact goes with every question; fine for dozens, recall them like chats if it grows to hundreds
    facts = _facts()
    if facts:
        parts.append("Things Sir asked you to remember:\n" + "\n".join(f'- Sir said: "{fact}"' for fact in facts))
    past = recall(question, skip_last)
    if past:
        parts.append("Earlier chats that may help:\n" + "\n".join(
            f"- {t['time']} Sir: {_short(t['user'])} | Chloro: {_short(t['chloro'])}" for t in past))
    return "[MEMORY]\n" + "\n".join(parts) + "\n" if parts else ""


def memory_answer(question: str) -> str | None:
    """Handles remember, forget, and "what do you remember about me" without the model."""
    q = question.strip()
    if LIST_FACTS_RE.search(q.lower()):
        facts = _facts()
        if not facts:
            return "You haven't asked me to remember anything yet, Sir."
        return "Here's what you asked me to remember, Sir. " + " ".join(f"{f.rstrip('.')}." for f in facts)

    remember = REMEMBER_RE.match(q)
    if remember and not remember.group(1).lower().startswith(QUESTION_WORDS):
        try:
            os.makedirs(MEMORY_DIR, exist_ok=True)
            with open(FACTS, "a", encoding="utf-8") as f:
                f.write(remember.group(1).strip() + "\n")
        except OSError:
            return "I couldn't save that, Sir."
        return "I'll remember that, Sir."

    forget = FORGET_RE.match(q)
    if forget:
        phrase = forget.group(1).lower()
        facts = _facts()
        kept = [f for f in facts if phrase not in f.lower()]
        if len(kept) == len(facts):
            return "I don't have anything like that to forget, Sir."
        try:
            with open(FACTS, "w", encoding="utf-8") as f:
                f.writelines(fact + "\n" for fact in kept)
        except OSError:
            return "I couldn't change my memory, Sir."
        return "Forgotten, Sir."

    return None
