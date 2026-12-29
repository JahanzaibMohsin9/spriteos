"""Lend the Claude Code on this computer to your SpriteOS, for as long as this runs.

    python scripts/lend_claude.py [control Sprite]        stop it with Ctrl+C

The site then builds apps with your Claude plan while your sign-in stays here. Every question
arrives as text and leaves as text: Claude runs with all its tools switched off, in an empty folder.
"""

import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SPRITE = sys.argv[1] if len(sys.argv) > 1 else "spriteos-control"
FOLDER = "/home/sprite/spriteos-cp"
# The question may choose these and nothing else. In particular it cannot switch a tool on.
ALLOWED = {"-p", "--safe-mode", "--tools", "--strict-mcp-config", "--no-session-persistence",
           "--model", "--effort", "--system-prompt", "--output-format", "--json-schema"}


def on_sprite(*command: str, upload: str = "") -> str:
    """Run something in the control plane's folder. Raises if it could not be reached."""
    script = f'cd {FOLDER} && exec .venv/bin/python -m app.lend "$@"'
    done = subprocess.run(
        ["flyctl", "sprites", "exec", "-s", SPRITE, "--no-stdin", "--no-port-forward",
         *(["--file", f"{upload}:/tmp/lent-answer.json"] if upload else []),
         "--", "bash", "-c", script, "lend", *command],
        capture_output=True, encoding="utf-8", errors="replace", timeout=90)
    if done.returncode:
        raise OSError(done.stderr.strip()[-200:] or "no answer")
    return done.stdout


def is_safe(args: list[str]) -> bool:
    flags = [a for a in args if a.startswith("-")]
    return set(flags) <= ALLOWED and "--tools" in args and args[args.index("--tools") + 1] == ""


def ask_claude(question: dict) -> dict:
    if not is_safe(question["args"]):
        return {"stdout": "", "stderr": "This computer refused an unexpected option."}
    with tempfile.TemporaryDirectory() as empty:
        done = subprocess.run(
            [shutil.which("claude"), *question["args"]], input=question["text"], cwd=empty,
            capture_output=True, encoding="utf-8", timeout=280)
    return {"stdout": done.stdout, "stderr": done.stderr[-500:]}


def main() -> None:
    if not shutil.which("claude"):
        sys.exit("Claude Code is not installed on this computer.")
    print(f"Lending Claude to {SPRITE}. Stop with Ctrl+C.", flush=True)
    while True:
        try:
            lines = [x for x in on_sprite("wait").splitlines() if x.startswith("{")]
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"Could not reach the Sprite, trying again: {exc}", flush=True)
            time.sleep(3)
            continue
        for line in lines:
            question, started = json.loads(line), time.time()
            print("Claude is thinking", flush=True)
            reply = ask_claude(question)
            print(f"Answered in {time.time() - started:.0f} s", flush=True)
            with tempfile.TemporaryDirectory() as folder:
                file = Path(folder, "answer.json")
                file.write_text(json.dumps(reply), "utf-8")
                for _ in range(5):
                    try:
                        on_sprite("answer", question["name"], "/tmp/lent-answer.json",
                                  upload=file.as_posix())
                        break
                    except (OSError, subprocess.TimeoutExpired):
                        time.sleep(2)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Stopped lending.")
