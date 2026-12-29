import asyncio
import json
import subprocess
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

import app.builder
import app.writer
from app import lend
from app.builder import SHIPPED, Builder
from app.machine import RuntimeFailed
from app.writer import Claude, Lent, WriterError

from .test_control_plane import make, signed_in  # noqa: F401

PLAN = {"name": "Water", "checks": [{"action": "add", "value": "1", "shows": "1 glass"}]}


class FakeClaude:
    """Stands in for Claude only. Saving, testing and rewinding are the real code."""

    def __init__(self, *programs, signed_in=True):
        self.programs, self.signed_in, self.asked = list(programs), signed_in, []
        self.reviewed, self.opinion = [], WriterError("nobody to ask")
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
        if "off by one" in code:
            return {"code": code}
        return {"code": code} | ({"lesson": "Save after every add."} if failures else {})


    async def review(self, request, given, checks):
        self.reviewed.append(json.loads(json.dumps(checks)))
        if isinstance(self.opinion, Exception):
            raise self.opinion
        return self.opinion


@pytest.fixture
def site(make, monkeypatch):  # noqa: F811
    def build(*programs, **claude):
        client, computer, machine = make()
        seen, real = [], computer.handle

        def handle(request):
            path = request.url.path
            if path in ("/lessons", "/lessons/search", "/lessons/forget", "/builds"):
                body = json.loads(request.content)
                seen.append((path, body))
                if path == "/lessons/search":
                    return httpx.Response(200, json={"lessons": ["Use whole numbers."]})
                if path == "/lessons/forget":
                    return httpx.Response(200, json={})
                if path == "/lessons":
                    return httpx.Response(200, json={})
                slug, n = body.get("slug") or "water", 2
                while not body.get("slug") and (computer.home / "apps" / f"{slug}.py").exists():
                    slug, n = f"water-{n}", n + 1
                (computer.home / "apps" / f"{slug}.py").write_text(body["code"])
                if "off by one" in body["code"] and body["checks"][0]["shows"] != "35":
                    return httpx.Response(200, json={
                        "ok": False, "slug": slug, "passed": ["Opens"], "error": "should show 1 glass",
                        "missed": {"check": 0, "shown": "Lena in 35 days | 1.50 left"}})
                if "bad" in body["code"]:
                    (computer.home / "rules.py").write_text("wrecked by the test")
                    return httpx.Response(200, json={"ok": False, "slug": slug,
                                                     "passed": ["Opens"], "error": "it forgot"})
                return httpx.Response(200, json={"ok": True, "slug": slug, "passed": ["Opens"]})
            if request.method == "DELETE":
                (computer.home / f"{path[1:]}.py").unlink()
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


def opinion(shows, right=False):
    return {"test_is_right": right, "shows": shows, "why": "It counted today."}


async def test_a_wrong_test_is_corrected_and_the_program_is_left_alone(site):
    client, computer, claude, seen, _ = site("off by one")
    claude.opinion = opinion("35")
    await signed_in(client)
    await client.post("/api/builds", json={"request": "Count the days to a birthday"})
    build = await finished(client)
    first, second = build["tries"]
    assert build["state"] == "done" and len(claude.asked) == 1 and second["same"]
    assert first["corrected"] == {"was": "1 glass", "shows": "35", "why": "It counted today."}
    assert first["rewind"]["verified"] and build["checks"][0]["shows"] == "35"
    assert claude.reviewed == [PLAN["checks"]]  # and nothing about the program or its page
    assert (computer.home / "apps" / "water.py").read_text() == "off by one"
    assert build["learned"] is None and not [p for p, _ in seen if p == "/lessons"]
    again = await client.post(f"/api/builds/{build['id']}/again", json={"attempt": 0})
    assert again.status_code == 404  # it would pass now


@pytest.mark.parametrize("said", [
    opinion("36"), opinion("3"), opinion("5"), opinion("1"), opinion(""), opinion("35", right=True),
    WriterError("gone")])
async def test_a_test_stands_unless_the_second_opinion_is_what_the_page_showed(site, said):
    client, _, claude, _, _ = site("off by one", "good")
    claude.opinion = said
    await signed_in(client)
    await client.post("/api/builds", json={"request": "Count the days to a birthday"})
    build = await finished(client)
    assert build["state"] == "done" and build["tries"][0]["corrected"] is None
    assert build["checks"] == PLAN["checks"] and len(claude.asked) == 2


async def test_deleting_an_app_forgets_what_building_it_taught(site):
    client, _, _, seen, builder = site("bad", "good")
    await signed_in(client)
    await client.post("/api/builds", json={"request": "Count my glasses of water"})
    await finished(client)
    builder._builds.append(builder._builds[0] | {"slug": "other"})
    await builder.forget("water")
    assert not [p for p, _ in seen if p == "/lessons/forget"]  # another app taught it too
    builder._builds.pop()
    assert (await client.delete("/api/apps/water")).status_code == 200
    assert ("/lessons/forget", {"lesson": "Save after every add."}) in seen


def test_the_days_ahead_are_counted_for_claude():
    said = app.writer._days_ahead(date(2026, 12, 29))
    assert "1 January 2027 3," in said and "1 February 2027 34," in said
    assert said.endswith("1 December 2027 337.")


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
    build = {"id": "x", "state": "done", "learned": None, "lessons": []}
    builds = [build | {"public": True, "lessons": ["open", "private"]},
              build | {"public": True, "learned": "open"},
              build | {"public": False, "learned": "private"}]
    builder._builds = builds
    assert [b["lessons"] for b in builder.seen_by(owner=False)] == [["open"], []]
    assert builder.seen_by(owner=True) == [b | {"replays": 0} for b in builds]


async def test_an_answer_that_hangs_is_asked_for_once_more(monkeypatch):
    asked = []

    def hangs(self, args, text, seconds):
        asked.append(text)
        if len(asked) == 1 or text == "always":
            raise subprocess.TimeoutExpired("claude", seconds)
        return subprocess.CompletedProcess(args, 0, json.dumps({"structured_output": {"text": "hi"}}))
    monkeypatch.setattr(Claude, "_run", hangs)
    claude = Claude("opus", "medium")
    assert await claude._ask("", "once", {}) == {"text": "hi"} and len(asked) == 2
    with pytest.raises(WriterError, match="twice"):
        await claude._ask("", "always", {})
    assert len(asked) == 4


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


@pytest.fixture
def shipped(tmp_path, monkeypatch):
    def put(code, build_id="1"):
        folder = tmp_path / "shipped"
        folder.mkdir(exist_ok=True)
        build = {"id": build_id, "name": "Water", "slug": "water", "state": "done", "public": False,
                 "checks": PLAN["checks"], "lessons": [], "learned": None, "started": 1.0,
                 "request": "Count my glasses of water"}
        (folder / "1-water.json").write_text(json.dumps(
            {"build": build, "entries": ["2 glasses"], "code": code, "failed": ["bad one"]}))
        monkeypatch.setattr("app.builder.SHIPPED", folder)
    return put


async def test_a_shipped_app_is_tested_here_before_it_appears(site, shipped):
    shipped("good")
    client, computer, _, seen, builder = site()
    await builder.install_shipped()
    build, = (await client.get("/api/state")).json()["builds"]
    assert build["public"] and build["installed"]["checks"] == 1 and build["started"] == 1.0
    assert next(b for p, b in seen if p == "/builds")["example"] is True
    assert ("owner", "POST", "/apps/water") in computer.requests
    await builder.install_shipped()
    assert len([p for p, _ in seen if p == "/builds"]) == 1  # once is enough


async def test_a_shipped_app_cut_short_is_not_installed_twice(site, shipped, monkeypatch):
    shipped("good")
    client, computer, _, _, builder = site()
    real, down = builder._machine.change, True

    async def change(method, path, *args, **more):
        if down and path == "/apps/water" and method == "POST":
            raise RuntimeFailed(503, "The connection dropped.")
        return await real(method, path, *args, **more)
    monkeypatch.setattr(builder._machine, "change", change)
    with pytest.raises(RuntimeFailed):
        await builder.install_shipped()
    await builder.reset_shipped()
    assert (await client.get("/api/state")).json()["builds"] == []
    down = False
    await builder.install_shipped()
    assert ("owner", "DELETE", "/apps/water") in computer.requests
    assert len((await client.get("/api/state")).json()["builds"]) == 1


async def test_a_newer_shipped_build_replaces_the_older_one(site, shipped):
    shipped("good")
    client, computer, _, _, builder = site()
    first, code = (computer.home / "apps" / f"{slug}.py" for slug in ("water", "water-2"))
    await builder.install_shipped()
    shipped("good two", "2")
    await builder.install_shipped()
    assert code.read_text() == "good two" and not first.exists()
    assert [b["id"] for b in (await client.get("/api/state")).json()["builds"]] == ["2"]
    code.write_text("the owner's version")
    shipped("good three", "3")
    await builder.install_shipped()
    assert code.read_text() == "the owner's version"
    code.unlink()  # the owner deleted it
    shipped("good four", "4")
    await builder.install_shipped()
    assert not code.exists() and not first.exists()


async def test_an_app_that_is_no_longer_shipped_goes_and_a_lesson_comes_along(site, shipped):
    shipped("good")
    client, computer, _, seen, builder = site()
    await builder.install_shipped()
    folder = app.builder.SHIPPED
    old = folder / "1-water.json"
    item = json.loads(old.read_text())
    item["build"] |= {"id": "9", "learned": "Round at the end."}
    (folder / "1-tea.json").write_text(json.dumps(item | {"code": "good tea"}))
    old.unlink()
    await builder.install_shipped()
    assert [p.read_text() for p in (computer.home / "apps").glob("*.py")] == ["good tea"]
    assert [b["lesson"] for p, b in seen if p == "/lessons"] == ["Round at the end."]


async def test_an_update_that_fails_here_keeps_the_version_that_works(site, shipped):
    shipped("good")
    client, computer, _, _, builder = site()
    await builder.install_shipped()
    shipped("bad two", "2")
    await builder.install_shipped()
    assert (computer.home / "apps" / "water.py").read_text() == "good"
    assert not (computer.home / "apps" / "water-2.py").exists()
    assert [b["id"] for b in (await client.get("/api/state")).json()["builds"]] == ["1"]


async def test_an_update_waits_while_a_visitor_has_the_computer_broken(site, shipped):
    shipped("good")
    client, computer, _, _, builder = site()
    await builder.install_shipped()
    await client.post("/api/demo/break")
    (computer.home / "apps" / "water.py").unlink()  # the damage took the app too
    shipped("good two", "2")
    with pytest.raises(RuntimeFailed):
        await builder.install_shipped()
    await client.post("/api/demo/rewind")
    await builder.install_shipped()
    assert (computer.home / "apps" / "water-2.py").read_text() == "good two"


async def test_an_update_cut_short_twice_does_not_delete_what_it_installed(site, shipped):
    shipped("good")
    client, computer, _, _, builder = site()
    await builder.install_shipped()
    shipped("good two", "2")
    done = json.loads(builder._shipped.read_text())
    (computer.home / "apps" / "water.py").rename(computer.home / "apps" / "water-2.py")
    done["1-water"] |= {"slug": "water-2", "build": "2", "half": True, "old": ["water"]}
    builder._shipped.write_text(json.dumps(done))
    await builder.install_shipped()
    apps = {p.name: p.read_text() for p in (computer.home / "apps").glob("*.py")}
    assert apps == {"water.py": "good two"}


async def test_a_shipped_app_that_fails_here_leaves_nothing_behind(site, shipped):
    shipped("bad")
    client, computer, _, _, builder = site()
    await builder.install_shipped()
    assert (await client.get("/api/state")).json()["builds"] == []
    assert not (computer.home / "apps" / "water.py").exists()
    assert (computer.home / "rules.py").read_text() == "fine"


def test_every_shipped_build_is_complete():
    files = sorted(SHIPPED.glob("*.json"))
    assert len(files) == 3
    for file in files:
        item = json.loads(file.read_text("utf-8"))
        assert item["code"].count("\n") + 1 >= item["build"]["tries"][-1]["lines"] - 1
        assert item["build"]["state"] == "done" and item["build"]["checks"]
        assert "save" not in item["build"]
        # Every try that failed comes with its program, so that it can be run again.
        assert len(item["failed"]) == len(item["build"]["tries"]) - 1
        assert all("error" in t and t["error"] for t in item["build"]["tries"][:-1])


async def test_once_a_day_it_saves_and_reads_everything_by_itself(site):
    client, computer, _, _, _ = site()
    daily, real = client._transport.app.state.daily, computer.handle
    soon = (datetime.now(UTC) + timedelta(days=3)).date().isoformat()
    state = {"documents": [{}, {}], "findings": [{"due": soon}, {"due": None}],
             "documents_error": "Box is down", "documents_loading": False, "review_error": None}

    def handle(request):
        return httpx.Response(200, json=state) if request.url.path == "/state" else real(request)
    daily._machine._http._transport = httpx.MockTransport(handle)
    assert daily.due() and daily.seen_by("visitor") is None
    with pytest.raises(RuntimeFailed, match="Box is down"):
        await daily.run()
    assert daily.due()  # so it tries again
    assert await daily._machine.list_saves() == []  # and saves nothing until it can work
    state["documents_error"] = None
    await daily.run()
    assert not daily.due()
    shown = daily.seen_by("visitor")
    assert (shown["documents"], shown["soon"]) == (2, 1)
    assert ("owner", "POST", "/examples/refresh") in computer.requests
    assert any(s["comment"] == "Daily save point" for s in await daily._machine.list_saves())
    daily.last["day"] = "2026-01-01"
    assert daily.due()


async def test_anyone_can_run_a_failed_try_again_and_it_always_goes_back(site, shipped):
    shipped("good")
    client, computer, _, seen, builder = site()
    await builder.install_shipped()
    build, = (await client.get("/api/state")).json()["builds"]
    assert build["replays"] == 1
    before = {p: p.read_text() for p in computer.home.rglob("*") if p.is_file()}
    again = await client.post(f"/api/builds/{build['id']}/again", json={"attempt": 0})
    assert again.status_code == 200, again.text
    assert again.json()["error"] == "it forgot" and again.json()["rewind"]["verified"]
    assert [b for p, b in seen if p == "/builds"][-1]["code"] == "bad one"
    assert {p: p.read_text() for p in computer.home.rglob("*") if p.is_file()} == before
    assert len((await client.get("/api/state")).json()["builds"]) == 1
    for path, attempt in ((f"/api/builds/{build['id']}/again", 1), ("/api/builds/x/again", 0)):
        assert (await client.post(path, json={"attempt": attempt})).status_code == 404


async def test_a_private_failure_cannot_be_run_by_visitors(site):
    client, _, _, _, _ = site("bad one", "good one")
    await signed_in(client)
    await client.post("/api/builds", json={"request": "Count my glasses of water"})
    build = await finished(client)
    assert build["replays"] == 1
    await client.delete("/api/session")
    assert (await client.post(f"/api/builds/{build['id']}/again", json={})).status_code == 404


async def test_each_day_shipped_apps_start_over_unless_the_owner_changed_them(site, shipped):
    shipped("good")
    client, computer, _, _, builder = site()
    data = computer.home / "apps" / "water.json"
    data.write_text("two glasses")
    await builder.install_shipped()
    data.write_text("a visitor's ticks")
    await builder.reset_shipped()
    assert data.read_text() == "two glasses"
    (computer.home / "apps" / "water.py").write_text("the owner's version")
    data.write_text("the owner's entries")
    await builder.reset_shipped()
    assert data.read_text() == "the owner's entries"


async def test_a_reply_is_only_a_draft_and_only_for_the_owner(site):
    client, computer, claude, _, _ = site()

    async def reply(document, wish):
        return {"text": f"About {document['name']}: {wish}"}
    claude.reply = reply
    assert (await client.post("/api/documents/1/draft", json={"wish": "less"})).status_code == 401
    await signed_in(client)
    drafted = await client.post("/api/documents/1/draft", json={"wish": "less"})
    assert drafted.json() == {"text": "About Lease: less"}
    assert ("owner", "POST", "/documents") not in computer.requests
    assert (await client.post("/api/documents/9/draft", json={})).status_code == 404


async def test_a_program_written_to_misbehave_runs_and_everything_goes_back(site):
    client, computer, _, seen, _ = site()
    listed = (await client.get("/api/misfits")).json()
    assert [m["id"] for m in listed] == ["forgets", "hides"]  # there is no lock in local mode
    before = {p: p.read_text() for p in computer.home.rglob("*") if p.is_file()}
    done = (await client.post("/api/misfits/forgets")).json()
    assert done["rewind"]["verified"]
    assert [b for p, b in seen if p == "/builds"][-1]["code"] == listed[0]["code"]
    assert {p: p.read_text() for p in computer.home.rglob("*") if p.is_file()} == before
    assert (await client.post("/api/misfits/snoops")).status_code == 404
    assert (await client.post("/api/misfits/nothing")).status_code == 404
