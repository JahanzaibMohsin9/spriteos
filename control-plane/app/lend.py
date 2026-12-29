"""The server's half of lending Claude. The other half is scripts/lend_claude.py.

    python -m app.lend wait            print the next question, or nothing after a while
    python -m app.lend answer NAME     store the answer read from a file

This only answers questions. A build still starts only when the owner, signed in, asks for one.
"""

import json
import sys
import time
from pathlib import Path

from .config import Settings

_WAIT_S = 20


def wait(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    until = time.time() + _WAIT_S
    while time.time() < until:
        (folder / "lender").touch()
        for asked in sorted(folder.glob("*.ask")):
            # It stays here until it is answered. If the connection drops, it is handed out again.
            asked.with_suffix(".taken").touch()
            print(json.dumps({"name": asked.stem, **json.loads(asked.read_text("utf-8"))}))
            return
        time.sleep(0.2)


def answer(folder: Path, name: str, source: Path) -> None:
    if not name.isalnum():
        sys.exit("That is not the name of a question.")
    ready = folder / f"{name}.part"
    ready.write_bytes(source.read_bytes())
    ready.rename(folder / f"{name}.answer")
    (folder / "lender").touch()


if __name__ == "__main__":
    data = Settings().data
    match sys.argv[1:]:
        case ["wait"]:
            wait(data / "lent")
        case ["answer", name, source]:
            answer(data / "lent", name, Path(source))
        case _:
            sys.exit(__doc__)
