"""Where documents and memory live: Box and Pinecone on a Sprite, plain files in local mode.

Both live outside this machine on a Sprite, so rewinding the machine does not touch them.
Local mode has no gateway. It uses files, says so everywhere, and records no service calls.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

from .gateway import ConnectorError, Gateway

EXAMPLES, PRIVATE = "Examples", "Documents"
MODEL, DIMENSION = "llama-text-embed-v2", 1024
_PINECONE = {"X-Pinecone-Api-Version": "2025-10"}
_TEXT = (".txt", ".md", ".csv")
MAX_TEXT = 20_000


@dataclass(frozen=True)
class Document:
    id: str
    name: str
    text: str
    updated_at: str
    example: bool


def safe_name(raw: str) -> str:
    stem = re.sub(r"[^\w .()-]", "", raw).strip(" .")[:80] or "Note"
    return stem if stem.lower().endswith(_TEXT) else f"{stem}.txt"


class Documents(Protocol):
    async def list(self) -> list[Document]: ...
    async def save(self, name: str, text: str, example: bool) -> Document: ...


class Memory(Protocol):
    async def remember(self, doc: Document) -> None: ...
    async def recall(self, query: str, private: bool) -> list[dict]: ...
    async def learn(self, lesson: str, about: str) -> None: ...
    async def lessons(self, about: str) -> list[str]: ...
    async def forget_lesson(self, lesson: str) -> None: ...


class BoxDocuments:
    """Only ever reads and writes its own folder, never the rest of the Box account."""

    def __init__(self, gateway: Gateway, folder: str) -> None:
        self._gateway, self._folder = gateway, folder
        self._folders: dict[bool, str] = {}
        self._texts: dict[tuple[str, str], str] = {}
        self._lock = asyncio.Lock()

    async def _items(self, folder: str) -> list[dict]:
        reply = await self._gateway.request(
            "box", "GET", f"/2.0/folders/{folder}/items", purpose="list a folder",
            params={"fields": "id,name,type,sha1,modified_at", "limit": 200})
        return reply.json()["entries"]

    async def _child(self, parent: str, name: str) -> str:
        for item in await self._items(parent):
            if item["type"] == "folder" and item["name"] == name:
                return item["id"]
        reply = await self._gateway.request(
            "box", "POST", "/2.0/folders", purpose=f"create the {name} folder",
            json={"name": name, "parent": {"id": parent}})
        return reply.json()["id"]

    async def _folder_ids(self) -> dict[bool, str]:
        async with self._lock:
            if not self._folders:
                root = await self._child("0", self._folder)
                self._folders = {
                    True: await self._child(root, EXAMPLES),
                    False: await self._child(root, PRIVATE),
                }
        return self._folders

    async def list(self) -> list[Document]:
        folders = await self._folder_ids()
        listed = await asyncio.gather(*(self._items(f) for f in folders.values()))
        wanted = [
            (item, example) for example, items in zip(folders, listed, strict=True)
            for item in items if item["type"] == "file" and item["name"].lower().endswith(_TEXT)
        ]
        texts = await asyncio.gather(*(self._text(item) for item, _ in wanted))
        return sorted(
            (Document(item["id"], item["name"], text, item["modified_at"], example)
             for (item, example), text in zip(wanted, texts, strict=True)),
            key=lambda doc: doc.updated_at, reverse=True)

    async def _text(self, item: dict) -> str:
        key = (item["id"], item["sha1"])
        if key not in self._texts:
            reply = await self._gateway.request(
                "box", "GET", f"/2.0/files/{item['id']}/content", purpose="read a document",
                follow_redirects=True)
            self._texts[key] = reply.text[:MAX_TEXT]
        return self._texts[key]

    async def save(self, name: str, text: str, example: bool) -> Document:
        name, data = safe_name(name), text.encode()
        folder = (await self._folder_ids())[example]
        same = next((i for i in await self._items(folder) if i["name"] == name), None)
        path = f"/upload/files/{same['id']}/content" if same else "/upload/files/content"
        attributes = json.dumps({"name": name, "parent": {"id": folder}})
        reply = await self._gateway.request(
            "box", "POST", path, purpose="save a document",
            files=[("attributes", (None, attributes)), ("file", (name, data, "text/plain"))])
        saved = reply.json()["entries"][0]
        if saved["sha1"] != hashlib.sha1(data).hexdigest():
            raise ConnectorError(f"Box stored something other than what was sent as {name}")
        return Document(saved["id"], name, text, saved["modified_at"], example)


class PineconeMemory:
    def __init__(self, gateway: Gateway, index: str) -> None:
        self._gateway, self._index = gateway, index
        self._ready = False

    async def _embed(self, text: str, kind: str) -> list[float]:
        reply = await self._gateway.request(
            "pinecone", "POST", "/embed", purpose=f"turn a {kind} into a vector",
            headers=_PINECONE, json={
                "model": MODEL, "parameters": {"input_type": kind, "truncate": "END"},
                "inputs": [{"text": text}]})
        return reply.json()["data"][0]["values"]

    async def _status(self, purpose: str) -> str:
        """missing, starting or ready. Ask Pinecone itself: writing to an index that does not
        exist makes the gateway wait 15 seconds and then answer 502, like a real outage."""
        reply = await self._gateway.request(
            "pinecone", "GET", f"/indexes/{self._index}", purpose=purpose, ok=(200, 404),
            headers=_PINECONE)
        if reply.status_code == 404:
            return "missing"
        self._ready = bool(reply.json()["status"]["ready"])
        return "ready" if self._ready else "starting"

    async def warm_up(self) -> None:
        """The first request after a start or a rewind is slow, so make it before anybody waits."""
        try:
            await self._status("get ready for a search")
        except ConnectorError:
            pass  # the search itself will say so, if it is still true by then

    async def _exists(self) -> bool:
        return self._ready or await self._status("check that the index exists") != "missing"

    async def _create_index(self) -> None:
        await self._gateway.request(
            "pinecone", "POST", "/indexes", purpose="create the index", ok=(200, 201, 409),
            headers=_PINECONE, json={
                "name": self._index, "vector_type": "dense", "dimension": DIMENSION,
                "metric": "cosine",
                "spec": {"serverless": {"cloud": "aws", "region": "us-east-1"}}})
        for _ in range(30):
            if await self._status("wait for the index") == "ready":
                return
            await asyncio.sleep(2)
        raise ConnectorError("the new Pinecone index was not ready after a minute")

    async def remember(self, doc: Document) -> None:
        if not await self._exists():
            await self._create_index()
        await self._gateway.request(
            "pinecone", "POST", f"/indexes/{self._index}/vectors/upsert",
            purpose="remember a document", headers=_PINECONE, json={"vectors": [{
                "id": f"box-{doc.id}",
                "values": await self._embed(f"{doc.name}\n{doc.text}", "passage"),
                "metadata": {"document_id": doc.id, "example": doc.example},
            }]})

    async def recall(self, query: str, private: bool) -> list[dict]:
        """The closest documents as {document_id, score}, best first."""
        if not await self._exists():  # nothing has been remembered yet
            return []
        body = {"vector": await self._embed(query, "query"), "topK": 4, "includeMetadata": True}
        if not private:
            body["filter"] = {"example": {"$eq": True}}
        reply = await self._gateway.request(
            "pinecone", "POST", f"/indexes/{self._index}/query", purpose="search memory",
            headers=_PINECONE, json=body)
        return [{"document_id": m["metadata"]["document_id"], "score": m["score"]}
                for m in reply.json()["matches"]]

    # What went wrong while building apps, and what fixed it. Kept apart from the documents.

    @staticmethod
    def _lesson_id(lesson: str) -> str:
        return hashlib.sha256(lesson.encode()).hexdigest()[:24]

    async def forget_lesson(self, lesson: str) -> None:
        if await self._exists():
            await self._gateway.request(
                "pinecone", "POST", f"/indexes/{self._index}/vectors/delete",
                purpose="forget a lesson", headers=_PINECONE,
                json={"namespace": "lessons", "ids": [self._lesson_id(lesson)]})

    async def learn(self, lesson: str, about: str) -> None:
        if not await self._exists():
            await self._create_index()
        await self._gateway.request(
            "pinecone", "POST", f"/indexes/{self._index}/vectors/upsert",
            purpose="remember a lesson", headers=_PINECONE,
            json={"namespace": "lessons", "vectors": [{
                "id": self._lesson_id(lesson),
                "values": await self._embed(f"{about}\n{lesson}", "passage"),
                "metadata": {"lesson": lesson},
            }]})

    async def lessons(self, about: str) -> list[str]:
        if not await self._exists():
            return []
        reply = await self._gateway.request(
            "pinecone", "POST", f"/indexes/{self._index}/query", purpose="look up lessons",
            headers=_PINECONE, json={"namespace": "lessons", "topK": 3, "includeMetadata": True,
                                     "vector": await self._embed(about, "query")})
        return [m["metadata"]["lesson"] for m in reply.json()["matches"]]


class LocalDocuments:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    async def list(self) -> list[Document]:
        if not self._folder.exists():
            return []
        docs = [Document(**json.loads(p.read_text("utf-8"))) for p in self._folder.glob("*.json")]
        return sorted(docs, key=lambda doc: doc.updated_at, reverse=True)

    async def save(self, name: str, text: str, example: bool) -> Document:
        from datetime import UTC, datetime
        name = safe_name(name)
        ident = hashlib.sha256(f"{example}/{name}".encode()).hexdigest()[:12]
        doc = Document(ident, name, text, datetime.now(UTC).isoformat(), example)
        self._folder.mkdir(parents=True, exist_ok=True)
        (self._folder / f"{ident}.json").write_text(json.dumps(asdict(doc)), "utf-8")
        return doc


_FILLER = frozenset("""about and any are been can did does for from get give had has have her him his how its
long make many more much not now our out she should some than that the their them then there they
this too was were what when where which who why will with would you your""".split())


def words(text: str) -> set[str]:
    """The words that say what a text is about."""
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2} - _FILLER


class LocalMemory:
    """Word matching, for development without Pinecone. The page says which one is in use."""

    def __init__(self, documents: LocalDocuments, folder: Path) -> None:
        self._documents, self._lessons = documents, folder / "lessons.json"

    async def remember(self, doc: Document) -> None:
        pass

    async def recall(self, query: str, private: bool) -> list[dict]:
        asked = words(query)
        scored = [
            {"document_id": d.id,
             "score": len(asked & words(f"{d.name} {d.text}")) / max(len(asked), 1)}
            for d in await self._documents.list() if private or d.example
        ]
        return sorted((s for s in scored if s["score"] > 0), key=lambda s: -s["score"])[:4]

    def _known(self) -> list[dict]:
        return json.loads(self._lessons.read_text("utf-8")) if self._lessons.exists() else []

    async def forget_lesson(self, lesson: str) -> None:
        self._lessons.parent.mkdir(parents=True, exist_ok=True)
        self._lessons.write_text(
            json.dumps([k for k in self._known() if k["lesson"] != lesson]), "utf-8")

    async def learn(self, lesson: str, about: str) -> None:
        await self.forget_lesson(lesson)
        self._lessons.write_text(
            json.dumps([*self._known(), {"lesson": lesson, "about": about}]), "utf-8")

    async def lessons(self, about: str) -> list[str]:
        asked = words(about)
        ranked = sorted(self._known(),
                        key=lambda k: -len(asked & words(f"{k['about']} {k['lesson']}")))
        return [k["lesson"] for k in ranked[:3]]
