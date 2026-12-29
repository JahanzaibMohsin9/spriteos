import asyncio
import json
import subprocess

import httpx
import pytest

from app.builder import Builder
from app import lend
from app.writer import Claude, Lent, WriterError

from .test_control_plane import make, signed_in  # noqa: F401

PLAN = {"name": "Water", "checks": [{"action": "add", "value": "1", "shows": "1 glass"}]}


class FakeClaude:
    """Stands in for Claude only. Saving, testing and rewinding are the real code."""

    def __init__(self, *programs, signed_in=True):
        self.programs, self.signed_in, self.asked = list(programs), signed_in, []
        self.go_on = asyncio.Event()
        self.go_on.set()

    async def ready(self):
        return self.signed_in

    async def plan(self, request, given):
        return json.loads(json.dumps(PLAN))

    async def write(self, request, given, plan, lessons, failures):
        self.asked.append({"lessons": lessons, "failures": list(failures), "given": given})
        await self.go_on.wait()
        code = self.programs.pop(0)
        if isinstance(code, Exception):
            raise code
        return {"code": code} | ({"lesson": "Save after every add."} if failures else {})


@pytest.fixture
def site(make, monkeypatch):  # noqa: F811
    def build(*programs, **claude):
        client, computer, machine = make()
        seen, real = [], computer.handle

        def handle(request):
            path = request.url.path
            if path in ("/lessons", "/lessons/search", "/builds"):
                body = json.loads(request.content)
                seen.append((path, body))
                if path == "/lessons/search":
                    return httpx.Response(200, json={"lessons": ["Use whole numbers."]})
                if path == "/lessons":
                    return httpx.Response(200, json={})
                (computer.home / "apps" / "water.py").write_text(body["code"])
                if "bad" in body["code"]:
                    (computer.home / "rules.py").write_text("wrecked by the test")
                    return httpx.Response(200, json={"ok": False, "slug": "water",
                                                     "passed": ["Opens"], "error": "it forgot"})
                return httpx.Response(200, json={"ok": True, "slug": "water", "passed": ["Opens"]})
            if path == "/state":
                return httpx.Response(200, json={
                    "apps": [{"slug": "water", "headline": "x"}],
                    "documents": [{"id": "1", "name": "Lease", "text": "Rent", "example": True},
                                  {"id": "2", "name": "Salary", "text": "Pay", "example": False}]})
            if path.endswith("/source"):
                return httpx.Response(200, json={"source": "old code"})
            return real(request)
        machine._http._transport = httpx.MockTransport(handle)
        writer = FakeClaude(*programs, **claude)
        client._transport.app.state.builder.writer = writer
        return client, computer, writer, seen, client._transport.app.state.builder
    return build


async def finished(client):
    for _ in range(200):
        build = (await client.get("/api/state")).json()["builds"][0]
        if build["state"] in ("done", "failed"):
            return build
        await asyncio.sleep(0.02)
    raise AssertionError(build)


async def test_a_failed_try_is_really_rewound_then_fixed_and_remembered(site):
    client, computer, claude, seen, _ = site("bad one", "good one")
    await signed_in(client)
    begun = await client.post("/api/builds", json={"request": "Count my glasses of water"})
    assert begun.status_code == 200, begun.text
    build = await finished(client)
    assert build["state"] == "done" and build["slug"] == "water" and build["lessons"]
    first, second = build["tries"]
    assert first["error"] == "it forgot" and first["rewind"]["verified"]
    assert second["error"] is None and second["rewind"] is None
    assert (computer.home / "rules.py").read_text() == "fine"
    assert (computer.home / "apps" / "water.py").read_text() == "good one"
    assert claude.asked[1]["failures"] == [{"code": "bad one", "error": "it forgot"}]
    assert build["learned"] == "Save after every add."
    assert ("/lessons", {"about": "Count my glasses of water",
                         "lesson": "Save after every add."}) in seen


async def test_three_failures_leave_the_computer_as_it_was(site):
    client, computer, _, seen, _ = site("bad", "bad", "bad")
    await signed_in(client)
    await client.post("/api/builds", json={"request": "Count my glasses of water"})
    build = await finished(client)
    assert build["state"] == "failed" and len(build["tries"]) == 3
    assert not (computer.home / "apps" / "water.py").exists()
    assert (computer.home / "rules.py").read_text() == "fine"
    assert not [path for path, _ in seen if path == "/lessons"]


async def test_changing_an_app_gives_claude_its_code_and_keeps_it_private(site):
    client, _, claude, seen, _ = site("good")
    await signed_in(client)
    await client.post("/api/builds", json={"request": "Show a total too", "slug": "water"})
    build = await finished(client)
    assert build["change"] and not build["public"]
    assert claude.asked[0]["given"]["app"]["code"] == "old code"
    assert next(b for p, b in seen if p == "/builds")["slug"] == "water"
    await client.delete("/api/session")
    seen_by_visitor = (await client.get("/api/state")).json()
    assert seen_by_visitor["builds"] == [] and not seen_by_visitor["can_build"]


@pytest.mark.parametrize(("document", "public"), [("1", True), ("2", False)])
async def test_an_app_from_a_private_document_is_never_shown_to_visitors(site, document, public):
    client, _, claude, seen, _ = site("good")
    await signed_in(client)
    body = {"request": "Make a checklist", "document_id": document, "public": True}
    assert (await client.post("/api/builds", json=body | {"document_id": "9"})).status_code == 404
    assert (await client.post("/api/builds", json=body)).status_code == 200
    assert (await finished(client))["public"] is public
    assert claude.asked[0]["given"]["document"]["id"] == document
    assert next(b for p, b in seen if p == "/builds")["example"] is public


async def test_claude_can_be_lent_and_taken_away(tmp_path, capsys, monkeypatch):
    lent = Lent(tmp_path / "lent")
    claude = Claude("opus", "medium", lent)
    monkeypatch.setattr("app.writer.shutil.which", lambda _: None)
    assert not await claude.ready()
    (lent.folder / "lender").touch()
    assert await claude.ready()
    asking = asyncio.create_task(claude.plan("Count water", {}))
    await asyncio.sleep(0.1)
    lend.wait(lent.folder)
    question = json.loads(capsys.readouterr().out)
    assert "Count water" in question["text"]
    assert question["args"][question["args"].index("--tools") + 1] == ""
    reply = tmp_path / "reply.json"
    reply.write_text(json.dumps({"stdout": json.dumps({"structured_output": {"name": "Water"}})}))
    lend.answer(lent.folder, question["name"], reply)
    assert await asking == {"name": "Water"}
    assert [p.name for p in lent.folder.iterdir()] == ["lender"]
    monkeypatch.setattr("app.writer.LENDER_GONE_S", -1)
    with pytest.raises(WriterError, match="went away"):
        await lent.ask({"args": [], "text": ""}, 5)


async def test_visitors_never_see_a_lesson_from_a_private_build(site):
    builder = site("good")[-1]
    build = {"state": "done", "learned": None, "lessons": []}
    builds = [build | {"public": True, "lessons": ["open", "private"]},
              build | {"public": True, "learned": "open"},
              build | {"public": False, "learned": "private"}]
    builder._builds = builds
    assert [b["lessons"] for b in builder.seen_by(owner=False)] == [["open"], []]
    assert builder.seen_by(owner=True) == builds


async def test_who_may_build_and_when(site):
    client, _, claude, _, _ = site(WriterError("Claude did not answer: limit reached"))
    body = {"request": "Count my glasses of water"}
    assert (await client.post("/api/builds", json=body)).status_code == 401
    await signed_in(client)
    claude.signed_in = False
    assert (await client.post("/api/builds", json=body)).status_code == 409
    claude.signed_in = True
    claude.go_on.clear()
    codes = [(await client.post("/api/builds", json=body)).status_code for _ in range(2)]
    assert codes == [200, 409]
    claude.go_on.set()
    assert "limit reached" in (await finished(client))["error"]


async def test_a_restart_in_the_middle_of_a_test_undoes_it(site):
    client, computer, _, _, builder = site()
    save = await builder._machine.save("before")
    (computer.home / "rules.py").write_text("half done")
    builder._builds = [{"id": "1", "state": "testing", "save": save, "public": False}]
    builder._keep()
    again = Builder(builder._machine, builder.writer)
    await again.start()
    assert (computer.home / "rules.py").read_text() == "fine"
    assert again._builds[0]["state"] == "failed" and not again.busy


async def test_claude_gets_no_tools_and_none_of_our_secrets(monkeypatch):
    calls = []

    def run(args, **more):
        calls.append((args, more))
        return subprocess.CompletedProcess(args, 0, json.dumps(
            {"is_error": False, "structured_output": PLAN}), "")
    monkeypatch.setattr("app.writer.shutil.which", lambda _: "claude")
    monkeypatch.setattr("app.writer.subprocess.run", run)
    monkeypatch.setenv("SPRITES_CONTROL_TOKEN", "t")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    assert await Claude("opus", "medium").plan("Count water", {}) == PLAN
    args, more = calls[0]
    assert args[args.index("--tools") + 1] == "" and "--safe-mode" in args
    assert not {"SPRITES_CONTROL_TOKEN", "ANTHROPIC_API_KEY"} & more["env"].keys()
    assert "Count water" in more["input"] and "Count water" not in " ".join(args)
