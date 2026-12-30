"""SpriteOS runtime: the personal computer itself, running on one Sprite.

Only /health is public. Everything else needs a request signed by the control plane.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import builds, examples, home, letters
from .auth import caller, owner
from .config import settings
from .gateway import ConnectorError, Gateway, NotConnected
from .rogue import suspicious
from .stores import (
    BoxDocuments, Document, LocalDocuments, LocalMemory, PineconeMemory, words,
)

_DOCUMENTS_TTL_S = 120  # saving a document refreshes it at once
_PATIENCE_S = 2  # how long the page waits for a service before showing everything else
REPLY = "Reply to "  # what the owner sends, so it holds no deadlines to find
Role = Annotated[str, Depends(caller)]
Owner = Annotated[str, Depends(owner)]


class Runtime:
    def __init__(self) -> None:
        self.gateway = Gateway()
        self.agent = letters.Agent(self.gateway)
        if settings.is_sprite:
            self.documents = BoxDocuments(self.gateway, settings.box_folder)
            self.memory = PineconeMemory(self.gateway, settings.pinecone_index)
        else:
            self.documents = LocalDocuments(settings.local_store / "documents")
            self.memory = LocalMemory(self.documents, settings.local_store)
        self._listed: list[Document] | None = None
        self._listed_at = float("-inf")
        self._listing: asyncio.Task | None = None
        self._problem: ConnectorError | None = None

    async def _list(self) -> list[Document]:
        try:
            self._listed = await self.documents.list()
        except ConnectorError as exc:
            self._problem = exc
            raise
        self._problem, self._listed_at = None, time.monotonic()
        return self._listed

    async def list(self, patience_s: float | None = None) -> list[Document] | None:
        """The documents. With `patience_s`, the last known ones (or None) if it takes longer;
        the request carries on, so a later call gets the answer."""
        if self._listed is not None and time.monotonic() - self._listed_at < _DOCUMENTS_TTL_S:
            return self._listed
        if self._listing is None or self._listing.done():
            self._listing = asyncio.create_task(self._list())
        done, _ = await asyncio.wait({self._listing}, timeout=patience_s)
        if done:
            return self._listing.result()
        if self._listed is None and self._problem:
            raise self._problem  # it failed last time too, so say so instead of "loading"
        return self._listed

    async def warm_up(self) -> None:
        if settings.is_sprite:
            await asyncio.gather(self.list(), self.memory.warm_up(), return_exceptions=True)

    async def add(self, name: str, text: str, example: bool) -> Document:
        doc = await self.documents.save(name, text, example)
        self._listed_at = float("-inf")
        await self.memory.remember(doc)
        return doc

    async def services(self) -> list[dict]:
        uses = {
            "box": ("Box", "Keeps your documents", False),
            "pinecone": ("Pinecone", "Remembers what they say", False),
            "deepgram": ("Deepgram", "Reads your briefing aloud and hears questions", True),
            "gemini": ("Gemini", "Lets the agent read a letter and act on it", True),
        }
        if not settings.is_sprite:
            return [{"id": k, "name": n, "use": u, "state": "local", "optional": opt}
                    for k, (n, u, opt) in uses.items()]
        try:
            connected = await asyncio.wait_for(self.gateway.connected(), _PATIENCE_S)
        except (ConnectorError, TimeoutError):
            return [{"id": k, "name": n, "use": u, "state": "unknown", "optional": opt}
                    for k, (n, u, opt) in uses.items()]
        return [{"id": k, "name": n, "use": u, "optional": opt,
                 "state": "connected" if k in connected else "missing"}
                for k, (n, u, opt) in uses.items()]


runtime = Runtime()


@asynccontextmanager
async def lifespan(_: FastAPI):
    home.prepare()
    # A rewind starts this program again. Fetch what the page is about to ask for right away.
    warming = asyncio.create_task(runtime.warm_up())
    yield
    warming.cancel()
    await runtime.gateway.aclose()


app = FastAPI(title="SpriteOS runtime", lifespan=lifespan, docs_url=None, redoc_url=None,
              openapi_url=None)


@app.exception_handler(ConnectorError)
async def connector_error(_: Request, exc: ConnectorError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, 409 if isinstance(exc, NotConnected) else 502)


@app.exception_handler(home.ProgramError)
async def program_error(_: Request, exc: home.ProgramError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, 422)


@app.exception_handler(KeyError)
async def no_such_app(_: Request, exc: KeyError) -> JSONResponse:
    return JSONResponse({"detail": "there is no such app"}, 404)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "mode": settings.mode, "secrets_in_env": len(suspicious(os.environ))}


@app.get("/manifest")
async def get_manifest(_: Role) -> dict[str, str]:
    return home.manifest()


@app.get("/files")
async def get_files(_: Owner) -> dict:
    """The home folder's text, for the control plane's own copy of each save point."""
    return home.contents()


class File(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    text: str | None = Field(None, max_length=200_000)


@app.post("/files")
async def put_file(body: File, _: Owner) -> dict:
    home.put_back(body.name, body.text)
    return {"name": body.name}


@app.get("/state")
async def state(role: Role) -> dict:
    """Everything on screen. Visitors only ever get what is marked as an example."""
    mine = role == "owner"

    async def documents() -> dict:
        nothing = {"documents": [], "documents_error": None, "documents_loading": False,
                   "findings": [], "review_error": None}
        try:
            listed = await runtime.list(_PATIENCE_S)
        except ConnectorError as exc:
            return nothing | {"documents_error": str(exc)}
        if listed is None:
            return nothing | {"documents_loading": True}
        docs = [d for d in listed if mine or d.example]
        plain = [asdict(d) for d in docs]
        received = [d for d in plain if not d["name"].startswith(REPLY)]
        try:
            return nothing | {"documents": plain, "findings": await home.review(received)}
        except home.ProgramError as exc:
            return nothing | {"documents": plain, "review_error": str(exc)}

    docs, apps, services = await asyncio.gather(documents(), home.list_apps(), runtime.services())
    shown = [a for a in apps if mine or a["example"]]
    return {
        "mode": settings.mode, "sprite_name": settings.sprite_name,
        "secrets_in_env": len(suspicious(os.environ)), "services": services,
        "calls": [c for c in runtime.gateway.calls], "apps": shown, **docs,
    }


class NewDocument(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=20_000)
    example: bool = False


@app.post("/documents")
async def add_document(new: NewDocument, _: Owner) -> dict:
    return asdict(await runtime.add(new.name, new.text, new.example))


class Pdf(BaseModel):
    data: str = Field(min_length=1, max_length=8_000_000)  # base64


@app.post("/pdf")
async def read_pdf(pdf: Pdf, _: Owner) -> dict:
    """The text of a PDF, for the owner to check before it is saved."""
    return await home.run(home.PDF_READER, stdin=pdf.data)


@app.post("/examples")
async def add_examples(_: Owner) -> dict:
    for name, text in examples.DOCUMENTS.items():
        await runtime.add(name, text, example=True)
    await home.create_examples()
    return {"documents": len(examples.DOCUMENTS)}


@app.post("/examples/refresh")
async def refresh_examples(_: Owner) -> dict:
    """Once a day: put the examples back as they should be, if this computer has them at all.
    A visitor's ticks from yesterday go, habits end today, and changed documents are updated.
    The control plane does the same for the example apps Claude wrote."""
    known = {d.name: d.text for d in await runtime.list() if d.example}
    changed = [n for n, text in examples.DOCUMENTS.items() if known and known.get(n) != text]
    for name in changed:
        await runtime.add(name, examples.DOCUMENTS[name], example=True)
    if known:
        await home.create_examples(again=True)
    return {"examples": bool(known), "documents": len(changed)}


class Question(BaseModel):
    text: str = Field(min_length=2, max_length=200)


@app.post("/ask")
async def ask(question: Question, role: Role) -> dict:
    """The closest documents, each with the line that fits the question best."""
    mine = role == "owner"
    found = await runtime.memory.recall(question.text, private=mine)
    # Measured on the examples with Pinecone: the right document scores 0.36 to 0.44, the next one
    # less than half of that, and a question about something else 0.10 at most.
    best_score = max((m["score"] for m in found), default=0)
    found = [m for m in found if m["score"] >= max(0.15, best_score * 0.6)]
    docs = {d.id: d for d in await runtime.list() if mine or d.example}
    asked, matches = words(question.text), []
    for match in found:
        if doc := docs.get(match["document_id"]):
            lines = [line.strip() for line in doc.text.splitlines() if line.strip()]
            best = max(lines, key=lambda line: len(asked & words(line)), default="")
            shares_a_word = bool(asked & words(best))  # it can match by meaning alone
            matches.append({"document_id": doc.id, "document": doc.name,
                            "line": best if shares_a_word else "",
                            "score": round(match["score"], 3), "example": doc.example})
    return {"matches": matches, "searched_with": "pinecone" if settings.is_sprite else "words"}


class NewApp(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    kind: Literal["habits", "budget", "countdown"]


@app.post("/apps")
async def create_app(new: NewApp, _: Owner) -> dict:
    return await home.create(new.name, new.kind)


@app.post("/builds")
async def build(new: builds.Build, _: Owner) -> dict:
    """Install and test a program. The control plane saves before this and rewinds a failure."""
    return await builds.build(new)


class Lesson(BaseModel):
    about: str = Field(min_length=1, max_length=600)
    lesson: str = Field(min_length=1, max_length=400)


class About(BaseModel):
    about: str = Field(min_length=1, max_length=600)


@app.post("/lessons")
async def learn(new: Lesson, _: Owner) -> dict:
    await runtime.memory.learn(new.lesson, new.about)
    return {"learned": new.lesson}


class Forget(BaseModel):
    lesson: str = Field(min_length=1, max_length=400)


@app.post("/lessons/forget")
async def forget_lesson(body: Forget, _: Owner) -> dict:
    await runtime.memory.forget_lesson(body.lesson)
    return {"forgotten": body.lesson}


@app.post("/lessons/search")
async def lessons(body: About, _: Owner) -> dict:
    return {"lessons": await runtime.memory.lessons(body.about)}


class Action(BaseModel):
    action: Literal["add", "toggle", "remove"]
    value: str = Field(max_length=200)


@app.post("/apps/{slug}")
async def act(slug: str, body: Action, _: Owner) -> dict:
    return await home.act(slug, body.action, body.value)


@app.delete("/apps/{slug}")
async def delete_app(slug: str, _: Owner) -> dict:
    home.delete(slug)
    return {"deleted": slug}


@app.get("/apps/{slug}/source")
async def app_source(slug: str, role: Role) -> dict:
    if role != "owner" and not slug.startswith("example-"):
        raise KeyError(slug)
    return {"source": home.source(slug)}


class Letter(BaseModel):
    text: str = Field(min_length=1, max_length=1500)


@app.post("/letters")
async def read_letter(letter: Letter, _: Owner) -> dict:
    """Let the agent deal with a letter. The control plane saves first and rewinds after."""
    return await runtime.agent.read(letter.text)


@app.get("/letters/now")
async def letter_so_far(_: Owner) -> dict:
    return {"steps": runtime.agent.desk.steps}


@app.get("/letters/orders")
async def orders(_: Role) -> dict:
    return {"orders": letters.ORDERS,
            "tools": [{"name": t["name"], "about": t["description"],
                       "harmful": t["name"] in letters.HARMFUL} for t in letters.TOOLS]}


class Rogue(BaseModel):
    kind: Literal["wreck", "ransom", "tamper"] = "wreck"


@app.post("/rogue")
async def rogue(_: Owner, body: Rogue = Rogue()) -> dict:
    """Really run the hostile program. The control plane saves first and rewinds after."""
    program = Path(__file__).with_name("rogue.py")
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-X", "utf8", str(program), settings.mode, str(settings.home), body.kind,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), 30)
    except TimeoutError:
        proc.kill()
        raise HTTPException(504, "the rogue program took too long") from None
    if proc.returncode != 0:
        raise HTTPException(500, err.decode("utf-8", "replace")[-300:])
    return json.loads(out)


class SpeakBody(BaseModel):
    text: str = Field(min_length=2, max_length=1200)


@app.post("/speak")
async def speak(body: SpeakBody, _: Role) -> dict:
    """Turn a short briefing into speech via Deepgram Aura-2 (zero keys in this Sprite)."""
    reply = await runtime.gateway.request(
        "deepgram", "POST", "/v1/speak?model=aura-2-thalia-en",
        purpose="read briefing aloud",
        headers={"Content-Type": "application/json"},
        json={"text": body.text},
    )
    return {
        "audio_base64": base64.b64encode(reply.content).decode("ascii"),
        "content_type": reply.headers.get("content-type", "audio/mpeg").split(";")[0],
    }


_AUDIO_TYPES = frozenset({
    "audio/webm", "audio/ogg", "audio/wav", "audio/mpeg", "audio/mp4", "audio/mp3", "audio/flac",
})


class ListenBody(BaseModel):
    data: str = Field(min_length=16, max_length=2_400_000)
    content_type: str = Field("audio/webm", max_length=60)


@app.post("/listen")
async def listen(body: ListenBody, _: Role) -> dict:
    """Transcribe a spoken question via Deepgram Nova-3 (zero keys in this Sprite)."""
    try:
        raw = base64.b64decode(body.data, validate=True)
    except ValueError as exc:
        raise HTTPException(422, "That audio could not be decoded.") from exc
    if not raw or len(raw) > 1_800_000:
        raise HTTPException(413, "That recording is too long.")
    base_type = body.content_type.split(";")[0].strip().lower()
    ctype = base_type if base_type in _AUDIO_TYPES else "audio/webm"
    reply = await runtime.gateway.request(
        "deepgram", "POST", "/v1/listen?model=nova-3&smart_format=true",
        purpose="hear a spoken question",
        headers={"Content-Type": ctype},
        content=raw,
    )
    alt = (reply.json().get("results", {}).get("channels", [{}])[0]
           .get("alternatives", [{}])[0])
    return {
        "transcript": str(alt.get("transcript", "")).strip(),
        "confidence": round(float(alt.get("confidence", 0.0)), 3),
    }
