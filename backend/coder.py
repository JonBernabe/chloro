import functools
import re
import time
from pathlib import Path

from dotenv import load_dotenv
from groq import APIConnectionError, Groq, GroqError, RateLimitError

from media import POLITE

# The only folders Chloro may save to. Add a line here to give him a new one.
PLACES = {
    "workspace": Path.home() / "chloro-workspace",
    "desktop": Path.home() / "Desktop",
    "documents": Path.home() / "Documents",
    "downloads": Path.home() / "Downloads",
}

# What people call each language, and the file ending it uses. Python is the default.
LANGUAGES = [
    (r"c\+\+", "C++", ".cpp"), (r"c#", "C#", ".cs"), (r"typescript\b", "TypeScript", ".ts"),
    (r"javascript\b", "JavaScript", ".js"), (r"java\b", "Java", ".java"), (r"html\b", "HTML", ".html"),
    (r"sql\b", "SQL", ".sql"), (r"(?:(?<=in )c\b|c(?= (?:program|function|code)\b))", "C", ".c"),
]

# A request to write code starts with one of these verbs...
CODE_RE = re.compile(POLITE + r"(?:help me |i (?:want|need) you to )?(write|code|program|create|make|build|generate|solve|implement)\b(.+)$",
                     re.IGNORECASE | re.DOTALL)
# ...and names something from programming, so "write an email to my boss" still goes to the local model
CODE_WORDS_RE = re.compile(
    r"\b(?:code|script|function|program|algorithm|leetcode|python|typescript|javascript|java|html|sql|"
    r"(?:two|three|four|[234]) ?sum|fizz ?buzz|palindrome|linked list|binary (?:search|tree))\b|\bc\+\+|\bc#|\bin c\b",
    re.IGNORECASE)
# "..., and save it to my desktop" at the end
SAVE_TO_RE = re.compile(r"(?:[,.]|\band\b|\bthen\b)[\s,]*(?:and |then )*save (?:it |this |that )?(?:to|in|on|into) "
                        r"(?:my |the )?([\w ]+?)(?: folder)?[.!?\s]*$", re.IGNORECASE)
# Left out of file names, so "the two sum problem in leetcode" becomes two_sum
NOT_A_NAME = set("a an the me my some of in on to for with that which using and please problem question leetcode code "
                 "script function program algorithm python typescript javascript java html sql c cs cpp file it".split())

load_dotenv()


@functools.cache
def _client() -> Groq:
    # Made on first use, so Chloro still starts when GROQ_API_KEY isn't set
    return Groq(timeout=30, max_retries=3)


def ask_coder(task):
    response = _client().chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[{"role": "user", "content": task}],
    )
    dirty = response.choices[0].message.content or ""
    return clean_code(dirty)


def clean_code(text):
    lines = text.strip().splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines)


def save_code(place, filename, code):
    """Saves code as a new file in one of PLACES and returns its path. Never overwrites a file."""
    folder = PLACES.get(place.lower())
    if folder is None:
        raise ValueError(f"I can't save to {place}. I can use: {', '.join(PLACES)}.")
    # No slashes or colons, so a name like "../other/file.py" can't leave the folder
    if not re.fullmatch(r"\w[\w .-]*", filename):
        raise ValueError(f"{filename} isn't a file name I can use.")
    folder.mkdir(exist_ok=True)
    path = folder / filename
    with open(path, "x", encoding="utf-8") as file:  # "x" fails if the file already exists
        file.write(code + "\n")
    return path


def _file_name(task, ending):
    words = [w for w in re.findall(r"[a-z0-9]+", task.lower()) if w not in NOT_A_NAME]
    return "_".join(words[:4]) + ending if words else None


def code_answer(question):
    """Writes the code Sir asked for, saves it and says where. Returns None if it isn't a coding request."""
    question = question.strip()
    request = CODE_RE.match(question)
    if not request:
        return None
    verb, task = request.groups()
    if verb.lower() not in ("code", "program") and not CODE_WORDS_RE.search(task):
        return None

    place = "workspace"
    save_to = SAVE_TO_RE.search(task)
    if save_to:
        place = save_to.group(1).lower()
        task = task[:save_to.start()]
        if place not in PLACES:
            return f"I can't save to {place}, Sir. I can use {', '.join(PLACES)}."

    language, ending = next(((name, ending) for pattern, name, ending in LANGUAGES
                             if re.search(r"\b" + pattern, task, re.IGNORECASE)), ("Python", ".py"))
    filename = _file_name(task, ending)
    if not filename:
        return None  # "can you code in python?" is a question, not a task

    try:
        code = ask_coder(f"{verb} {task.strip()}\n\nUse {language}. Reply with only the code, with no explanation.")
    except RateLimitError:
        return "I've reached the free coding limit for now, Sir. Please try again later."
    except APIConnectionError:
        return "I couldn't reach the coding model, Sir."
    except GroqError:
        return "The coding model returned an error, Sir. Please check the Groq key."
    if not code:
        return "The coding model didn't send any code, Sir."

    stem = filename[:-len(ending)]
    for number in range(1, 100):
        name = filename if number == 1 else f"{stem}_{number}{ending}"
        try:
            save_code(place, name, code)
            return f"I've saved {name} to your {place}, Sir. I haven't tested it."
        except FileExistsError:
            continue  # keep the old file and try the next number
        except OSError:
            break
    return f"I wrote the code, Sir, but I couldn't save it to your {place}."


if __name__ == "__main__":
    start = time.time()
    code = ask_coder("Write a Python function that adds two numbers. Reply with only the code.")
    print(code)
    print(f"Took {time.time() - start:.1f} seconds")
    try:
        print(f"Saved to {save_code('desktop', 'add.py', code)}")
    except FileExistsError:
        print("add.py is already there, so I didn't replace it.")
