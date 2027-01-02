import re
import time
from pathlib import Path

from dotenv import load_dotenv
from groq import Groq

# The only folders Chloro may save to. Add a line here to give him a new one.
PLACES = {
    "workspace": Path.home() / "chloro-workspace",
    "desktop": Path.home() / "Desktop",
    "documents": Path.home() / "Documents",
    "downloads": Path.home() / "Downloads",
}

load_dotenv()
client = Groq(timeout=30, max_retries=3)


def ask_coder(task):
    response = client.chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[{"role": "user", "content": task}],
    )
    dirty = response.choices[0].message.content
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


if __name__ == "__main__":
    start = time.time()
    code = ask_coder("Write a Python function that adds two numbers. Reply with only the code.")
    print(code)
    print(f"Took {time.time() - start:.1f} seconds")
    try:
        print(f"Saved to {save_code('desktop', 'add.py', code)}")
    except FileExistsError:
        print("add.py is already there, so I didn't replace it.")
