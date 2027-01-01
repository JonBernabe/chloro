import subprocess

CHLORO_SH =  "/mnt/c/Users/jon/chloro/shell/chloro-sh"
def run_command(*args):
    try:
        result = subprocess.run(["wsl.exe", "-e", CHLORO_SH, *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout
def storage_answer():
    output = run_command("df", "-h", "/mnt/c")
    if output is None:
        return "I couldn't check the storage, Sir."
    line = output.splitlines()[1]
    parts = line.split()
    free = parts[3]
    return f"You have {free} free on your C drive, Sir."
def shell_answer(question):
    text = question.lower()
    if "storage" in text or "disk space" in text:
        return storage_answer()
    return None
if __name__ == "__main__":
    print(run_command("df", "-h", "/mnt/c"))
    print(run_command("ls"))
    print(shell_answer("How much storage is left?"))
    print(shell_answer("Tell me a joke"))