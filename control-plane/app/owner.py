"""Set the owner key: `python -m app.owner`. Only a salted hash is stored, and nothing is shown."""

import getpass
import sys

from .auth import Sessions
from .config import Settings

if __name__ == "__main__":
    key = getpass.getpass("New owner key (at least 12 characters, not shown): ")
    if len(key) < 12:
        sys.exit("That is too short. Nothing was changed.")
    if getpass.getpass("Type it again: ") != key:
        sys.exit("Those are different. Nothing was changed.")
    Sessions(Settings().data).set_key(key)
    print("Saved. Sign in on the website with it. Anyone signed in before is now signed out.")
