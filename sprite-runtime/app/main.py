"""SpriteOS runtime: the personal computer itself, running on one Sprite.

Only /health is public. Everything else needs a request signed by the control plane.
"""

from __future__ import annotations

import asyncio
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

from . import examples, home
from .auth import caller, owner
from .config import settings
from .gateway import ConnectorError, Gateway, NotConnected
from .rogue import suspicious
from .stores import (
    BoxDocuments, Document, LocalDocuments, LocalMemory, PineconeMemory, words,
)

_DOCUMENTS_TTL_S = 120  # saving a document refreshes it at once
Role = Annotated[str, Depends(caller)]
Owner = Annotated[str, Depends(owner)]


class Runtime:
    def __init__(self) -> None:
        self.gateway = Gateway()
        if settings.is_sprite:
            self.documents = BoxDocuments(self.gateway, settings.box_folder)
            self.memory = PineconeMemory(self.gateway, settings.pinecone_index)
        else:
            self.documents = LocalDocuments(settings.local_store / "documents")
            self.memory = LocalMemory(self.documents)
        self._listed: list[Document] = []
        self._listed_at = float("-inf")
        self._lock = asyncio.Lock()

    async def list(self) -> list[Document]:
        async with self._lock:
            if time.monotonic() - self._listed_at > _DOCUMENTS_TTL_S:
                self._listed = await self.documents.list()
                self._listed_at = time.monotonic()
            return self._listed

    async def add(self, name: str, text: str, example: bool) -> Document:
        doc = await self.documents.save(name, text, example)
        self._listed_at = float("-inf")
        await self.memory.remember(doc)
        return doc

    async def services(self) -> list[dict]:
        uses = {"box": ("Box", "Keeps your documents"),
                "pinecone": ("Pinecone", "Remembers what they say")}
        if not settings.is_sprite:
            return [{"id": k, "name": n, "use": u, "state": "local"} for k, (n, u) in uses.items()]
        try:
            connected = await self.gateway.connected()
        except ConnectorError:
            return [{"id": k, "name": n, "use": u, "state": "unknown"} for k, (n, u) in uses.items()]
        return [{"id": k, "name": n, "use": u,
                 "state": "connected" if k in connected else "missing"}
                for k, (n, u) in uses.items()]


runtime = Runtime()


@asynccontextmanager
async def lifespan(_: FastAPI):
    home.prepare()
    yield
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


@app.get("/state")
async def state(role: Role) -> dict:
    """Everything on screen. Visitors only ever get what is marked as an example."""
    mine = role == "owner"

    async def documents() -> dict:
        try:
            docs = [d for d in await runtime.list() if mine or d.example]
        except ConnectorError as exc:
            return {"documents": [], "documents_error": str(exc), "findings": [],
                    "review_error": None}
        plain = [asdict(d) for d in docs]
        try:
            return {"documents": plain, "documents_error": None,
                    "findings": await home.review(plain), "review_error": None}
        except home.ProgramError as exc:
            return {"documents": plain, "documents_error": None, "findings": [],
                    "review_error": str(exc)}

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


@app.post("/documents")
async def add_document(new: NewDocument, _: Owner) -> dict:
    return asdict(await runtime.add(new.name, new.text, example=False))


@app.post("/examples")
async def add_examples(_: Owner) -> dict:
    for name, text in examples.DOCUMENTS.items():
        await runtime.add(name, text, example=True)
    await home.create_examples()
    return {"documents": len(examples.DOCUMENTS)}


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


@app.post("/rogue")
async def rogue(_: Owner) -> dict:
    """Really run the hostile program. The control plane saves first and rewinds after."""
    program = Path(__file__).with_name("rogue.py")
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-X", "utf8", str(program), settings.mode, str(settings.home),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), 30)
    except TimeoutError:
        proc.kill()
        raise HTTPException(504, "the rogue program took too long") from None
    if proc.returncode != 0:
        raise HTTPException(500, err.decode("utf-8", "replace")[-300:])
    return json.loads(out)
