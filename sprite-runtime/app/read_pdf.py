"""Reads the text of one PDF: base64 on stdin, JSON on stdout.

A PDF from an email is somebody else's file, and a parser is a classic way in. So this runs as its
own program, locked in like an app: no network, no keys, and nothing it may write outside the apps.
"""

import base64
import io
import json
import sys

from pypdf import PdfReader

PAGES, LETTERS = 40, 20_000

if __name__ == "__main__":
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (600 << 20, 600 << 20))
    except ImportError:  # not on Windows
        pass
    try:
        pages = PdfReader(io.BytesIO(base64.b64decode(sys.stdin.read()))).pages
        text = "\n\n".join((page.extract_text() or "").strip() for page in pages[:PAGES]).strip()
    except Exception as exc:
        sys.exit(f"This PDF could not be read ({type(exc).__name__}).")
    if not text:
        sys.exit("This PDF has no text in it. It is probably a scan.")
    print(json.dumps({"text": text[:LETTERS], "pages": len(pages)}))
