"""The Sprites gateway with Box and Pinecone behind it, as strict as the real ones."""

import hashlib
import json
import re

import httpx

GATEWAY = "http://sprite.internal/v1/gateway"


class Cloud:
    def __init__(self, connected=("box", "pinecone")):
        self.connected = list(connected)
        self.folders = {"0": ("All Files", None), "77": ("Tax returns", "0")}
        self.files = {"900": {"name": "taxes.txt", "parent": "0", "data": b"private root file"}}
        self.index_name, self.index_ready, self.vectors = None, 0, {}
        self.fail, self.hiccups = {}, {}
        self.thoughts, self.asked, self.used_up = [], [], set()  # what Gemini answers, in order

    def transport(self):
        return httpx.MockTransport(self.handle)

    def handle(self, request):
        assert "authorization" not in request.headers, "this machine must never send a credential"
        path = request.url.path.removeprefix("/v1/gateway")
        if path == "/list":
            return httpx.Response(200, json={"connections": [
                {"provider": p, "gateway_base_url": f"{GATEWAY}/{p}/conn"} for p in self.connected]})
        provider, _, rest = path[1:].split("/", 2)
        if self.hiccups.get(provider):
            self.hiccups[provider] -= 1
            return httpx.Response(502, text="a passing failure")
        if provider in self.fail:
            return httpx.Response(self.fail[provider], text="upstream trouble")
        return getattr(self, provider)(request, f"/{rest}")

    def box(self, request, path):
        if m := re.fullmatch(r"/2\.0/folders/(\d+)/items", path):
            entries = [{"type": "folder", "id": i, "name": n}
                       for i, (n, parent) in self.folders.items() if parent == m[1]]
            entries += [self._entry(i) for i, f in self.files.items() if f["parent"] == m[1]]
            return httpx.Response(200, json={"entries": entries})
        if path == "/2.0/folders" and request.method == "POST":
            body = json.loads(request.content)
            ident = str(1000 + len(self.folders))
            self.folders[ident] = (body["name"], body["parent"]["id"])
            return httpx.Response(201, json={"id": ident})
        if m := re.fullmatch(r"/2\.0/files/(\d+)/content", path):
            return httpx.Response(200, content=self.files[m[1]]["data"])
        if m := re.fullmatch(r"/upload/files(?:/(\d+))?/content", path):
            boundary = request.headers["content-type"].split("boundary=")[1].encode()
            first, second = request.content.split(b"--" + boundary)[1:3]
            assert b'name="attributes"' in first, "Box needs attributes before the file"
            about = json.loads(first.split(b"\r\n\r\n", 1)[1])
            data = second.split(b"\r\n\r\n", 1)[1].removesuffix(b"\r\n")
            taken = [i for i, f in self.files.items()
                     if (f["name"], f["parent"]) == (about["name"], about["parent"]["id"])]
            if taken and not m[1]:
                return httpx.Response(409, json={"code": "item_name_in_use"})
            ident = m[1] or str(2000 + len(self.files))
            self.files[ident] = {"name": about["name"], "parent": about["parent"]["id"],
                                 "data": data}
            return httpx.Response(201, json={"entries": [self._entry(ident)]})
        return httpx.Response(404, json={"code": "not_found"})

    def _entry(self, ident):
        file = self.files[ident]
        return {"type": "file", "id": ident, "name": file["name"],
                "sha1": hashlib.sha1(file["data"]).hexdigest(),
                "modified_at": f"2026-12-29T00:00:{int(ident) % 60:02}Z"}

    def gemini(self, request, path):
        model = re.fullmatch(r"/v1beta/models/([\w.-]+):generateContent", path)[1]
        body = json.loads(request.content)
        assert set(body) <= {"systemInstruction", "contents", "tools", "generationConfig"}
        # A tool's result must follow the call it answers, one for one.
        for before, after in zip(body["contents"], body["contents"][1:]):
            called = [p["functionCall"]["name"] for p in before["parts"] if "functionCall" in p]
            answered = [p["functionResponse"]["name"] for p in after["parts"]
                        if "functionResponse" in p]
            assert called == answered
        self.asked.append((model, body))
        if model in self.used_up:
            return httpx.Response(429, json={"error": {"status": "RESOURCE_EXHAUSTED"}})
        parts = [{"text": t} if isinstance(t, str) else {
            "functionCall": {"name": t[0], "args": t[1]}, "thoughtSignature": "c2ln"}
            for t in self.thoughts.pop(0)]
        return httpx.Response(200, json={"candidates": [
            {"content": {"role": "model", "parts": parts}, "finishReason": "STOP"}]})

    def pinecone(self, request, path):
        assert request.headers["x-pinecone-api-version"] == "2025-10"
        body = json.loads(request.content or b"{}")
        if path == "/embed":
            assert body["parameters"]["input_type"] in ("passage", "query")
            return httpx.Response(200, json={"data": [
                {"values": self._vector(i["text"])} for i in body["inputs"]]})
        if path == "/indexes" and request.method == "POST":
            self.index_name = body["name"]
            return httpx.Response(201, json={})
        if not self.index_name or not path.startswith(f"/indexes/{self.index_name}"):
            if path.count("/") > 2:  # what the live gateway says for a missing index's own host
                return httpx.Response(502, json={"error": "could not resolve the upstream target"})
            return httpx.Response(404, json={"error": "no such index"})
        if path.endswith("/vectors/upsert"):
            for vector in body["vectors"]:
                self.vectors[vector["id"]] = vector | {"space": body.get("namespace", "")}
            return httpx.Response(200, json={"upsertedCount": len(body["vectors"])})
        if path.endswith("/vectors/delete"):
            for ident in body["ids"]:
                assert self.vectors[ident]["space"] == body["namespace"]
                del self.vectors[ident]
            return httpx.Response(200, json={})
        if path.endswith("/query"):
            wanted = body.get("filter", {}).get("example", {}).get("$eq")
            matches = [
                {"id": i, "metadata": v["metadata"],
                 "score": sum(a * b for a, b in zip(v["values"], body["vector"], strict=True))}
                for i, v in self.vectors.items()
                if v["space"] == body.get("namespace", "")
                and (wanted is None or v["metadata"]["example"] == wanted)]
            matches.sort(key=lambda m: -m["score"])
            return httpx.Response(200, json={"matches": matches[:body["topK"]]})
        self.index_ready += 1
        return httpx.Response(200, json={"status": {"ready": self.index_ready > 1}})

    def deepgram(self, request, path):
        if path == "/v1/speak" and request.method == "POST":
            body = json.loads(request.content or b"{}")
            assert body.get("text")
            return httpx.Response(200, content=b"ID3fake-mp3-audio", headers={"Content-Type": "audio/mpeg"})
        if path == "/v1/listen" and request.method == "POST":
            assert request.content
            return httpx.Response(200, json={
                "results": {"channels": [{"alternatives": [
                    {"transcript": "How long do I have to return the gifts?", "confidence": 0.98}
                ]}]}})
        return httpx.Response(404, json={"error": "not_found"})

    @staticmethod
    def _vector(text):
        values = [0.0] * 1024
        for word in re.findall(r"[a-z]{4,}", text.lower()):
            values[int(hashlib.md5(word.encode()).hexdigest(), 16) % 1024] += 1
        size = sum(v * v for v in values) ** 0.5 or 1
        return [v / size for v in values]
