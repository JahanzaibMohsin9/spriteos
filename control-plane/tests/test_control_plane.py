import asyncio
import base64
import hashlib
import json
import time

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

import app.web
from app.auth import Sessions, Signer
from app.config import Settings
from app.voice import briefing
from app.web import create_app
from app.saves import Asleep, SaveError, SpriteSaves


class Computer:
    """A runtime whose home folder is real, so local save points really restore it."""

    def __init__(self, home):
        self.home, self.requests, self.break_apps = home, [], False
        (home / "apps").mkdir(parents=True)
        (home / "rules.py").write_text("fine")

    def handle(self, request):
        claims, signature = request.headers["x-spriteos-auth"].split(".")
        raw = base64.b64decode(claims)
        self.key.verify(base64.b64decode(signature), raw)
        said = json.loads(raw)
        assert said["body"] == hashlib.sha256(request.content).hexdigest()
        assert (said["method"], said["path"]) == (request.method, request.url.path)
        self.requests.append((said["role"], request.method, request.url.path))
        if request.url.path == "/manifest":
            return httpx.Response(200, json={
                p.relative_to(self.home).as_posix(): p.read_text()
                for p in self.home.rglob("*") if p.is_file()})
        if request.url.path == "/files" and request.method == "GET":
            return httpx.Response(200, json={
                p.relative_to(self.home).as_posix(): p.read_text()
                for p in self.home.rglob("*") if p.is_file()})
        if request.url.path == "/files":
            said = json.loads(request.content)
            (self.home / said["name"]).write_text(said["text"])
            return httpx.Response(200, json={})
        if request.url.path == "/rogue":
            (self.home / "rules.py").write_text("broken")
            return httpx.Response(200, json={"keys_found": 0, "damage": ["rules"]})
        if request.url.path == "/letters" and request.method == "POST":
            return self.agent(json.loads(request.content)["text"])
        if request.url.path == "/letters/now":
            return httpx.Response(200, json={"steps": []})
        if request.url.path == "/apps":
            (self.home / "apps" / "new.py").write_text("app")
            return httpx.Response(200, json={"ok": not self.break_apps, "error": "boom"})
        return httpx.Response(200, json={"ok": True})


@pytest.fixture
def make(tmp_path):
    def build(**env):
        settings = Settings(_env_file=None, **({
            "CONTROL_DATA": tmp_path / "data", "SPRITEOS_HOME": tmp_path / "home",
            "CONTROL_STATIC": tmp_path / "none", "OWNER_KEY": "correct horse", "DEMO_GAP_S": 0,
        } | env))
        computer = Computer(tmp_path / "home") if not (tmp_path / "home").exists() else None
        computer = computer or build.computer
        build.computer = computer
        computer.key = Ed25519PublicKey.from_public_bytes(
            base64.b64decode(Signer(settings.data).public))
        app = create_app(settings, httpx.MockTransport(computer.handle))
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://os.test")
        return client, computer, app.state.machine
    return build


async def signed_in(client):
    assert (await client.post("/api/session", json={"key": "correct horse"})).status_code == 200


CHANGES = [("POST", "/api/documents", {"name": "a", "text": "b"}), ("POST", "/api/examples", None),
           ("POST", "/api/apps", {"name": "a", "kind": "habits"}), ("DELETE", "/api/apps/a", None),
           ("POST", "/api/apps/a", {"action": "add", "value": "b"}), ("POST", "/api/saves", None),
           ("POST", "/api/saves/save-1/rewind", None)]


async def test_visitors_cannot_change_anything(make):
    client, computer, _ = make()
    for method, path, body in CHANGES:
        assert (await client.request(method, path, json=body)).status_code == 401, path
    assert (await client.post("/api/session", json={"key": "wrong"})).status_code == 401
    client.cookies.set("spriteos_owner", "9999999999.forged")
    assert (await client.post("/api/examples")).status_code == 401
    assert computer.requests == []


async def test_the_old_open_doors_are_gone(make):
    client, _, _ = make()
    assert (await client.put("/api/external-vault/box", json={"data": []})).status_code == 404
    assert (await client.post("/api/restore", json={"checkpoint_id": "v1"})).status_code == 404
    assert (await client.post("/api/checkpoints", json={})).status_code == 404


async def test_the_owner_can_and_can_sign_out(make):
    client, computer, _ = make()
    await signed_in(client)
    assert (await client.get("/api/state")).json()["role"] == "owner"
    assert (await client.post("/api/documents", json={"name": "a", "text": "b"})).status_code == 200
    assert computer.requests[-1] == ("owner", "POST", "/documents")
    await client.delete("/api/session")
    assert (await client.get("/api/state")).json()["role"] == "visitor"


async def test_guessing_the_key_is_slowed_down(make):
    client, _, _ = make()
    codes = [(await client.post("/api/session", json={"key": str(i)})).status_code for i in range(9)]
    assert codes == [401] * 8 + [429]


async def test_without_an_owner_key_a_deployed_site_is_view_only(make):
    client, _, _ = make(OWNER_KEY="", SPRITEOS_MODE="sprite", SPRITES_CONTROL_TOKEN="t")
    assert (await client.post("/api/session", json={"key": ""})).status_code == 409
    assert (await client.post("/api/examples")).status_code == 401
    client, _, _ = make(OWNER_KEY="")
    assert (await client.post("/api/examples")).status_code == 200  # your own machine


async def test_changing_the_key_signs_everyone_out(tmp_path):
    cookie = Sessions(tmp_path, "old").open("old")
    assert Sessions(tmp_path, "old").valid(cookie) and not Sessions(tmp_path, "new").valid(cookie)


async def test_a_key_set_on_the_server_is_hashed_and_works_at_once(make, tmp_path):
    client, _, _ = make(OWNER_KEY="", SPRITEOS_MODE="sprite", SPRITES_CONTROL_TOKEN="t")
    Sessions(tmp_path / "data").set_key("a long owner key")
    assert "a long" not in (tmp_path / "data" / "owner.hash").read_text()
    assert (await client.post("/api/session", json={"key": "guess"})).status_code == 401
    assert (await client.post("/api/session", json={"key": "a long owner key"})).status_code == 200


async def test_a_forgotten_mode_never_makes_visitors_the_owner(make):
    client, computer, _ = make(OWNER_KEY="", SPRITES_CONTROL_TOKEN="t")  # SPRITEOS_MODE not set
    for method, path, body in CHANGES:
        assert (await client.request(method, path, json=body)).status_code == 401, path
    assert computer.requests == []


async def test_other_sites_cannot_send_changes(make):
    client, _, _ = make()
    await signed_in(client)
    evil = {"Origin": "https://evil.example"}
    assert (await client.post("/api/examples", headers=evil)).status_code == 403
    assert (await client.post("/api/demo/break", headers=evil)).status_code == 403
    for site in ("cross-site", "same-site"):  # another app on the same domain is still another site
        reply = await client.post("/api/examples", headers={"Sec-Fetch-Site": site})
        assert reply.status_code == 403
    same = await client.post("/api/examples", headers={"Origin": "http://os.test"})
    assert same.status_code == 200
    proxied = {"Origin": "https://public.example", "Sec-Fetch-Site": "same-origin"}
    assert (await client.post("/api/examples", headers=proxied)).status_code == 200


async def test_anyone_can_break_it_and_it_always_comes_back(make):
    client, computer, machine = make()
    broken = (await client.post("/api/demo/break")).json()
    assert broken["phase"] == "broken" and (computer.home / "rules.py").read_text() == "broken"
    assert (await client.post("/api/demo/break")).status_code == 409
    await signed_in(client)
    assert (await client.post("/api/examples")).status_code == 409  # not while it is broken
    done = (await client.post("/api/demo/rewind")).json()
    assert done["phase"] == "done" and done["result"]["verified"]
    assert (computer.home / "rules.py").read_text() == "fine"
    assert (await client.post("/api/demo/rewind")).json() == done  # a second press is harmless
    saves = await machine.saves.list()
    await client.post("/api/demo/break")
    assert await machine.saves.list() == saves  # nothing had changed, so no new save point
    await client.post("/api/demo/rewind")


async def test_it_shows_exactly_what_changed_but_not_the_owners_things(make):
    client, computer, _ = make()
    (computer.home / "apps" / "salary.json").write_text('{"pay": 1}')
    (computer.home / "apps" / "example-budget.json").write_text('{"price": 215}')
    real = computer.handle

    def tamper(request):
        if request.url.path == "/rogue":
            assert json.loads(request.content) == {"kind": "tamper"}
            (computer.home / "apps" / "salary.json").write_text('{"pay": 2}')
            (computer.home / "apps" / "example-budget.json").write_text('{"price": 108}')
        return real(request)
    client._transport.app.state.machine._http._transport = httpx.MockTransport(tamper)
    seen = (await client.post("/api/demo/break", json={"kind": "tamper"})).json()
    changes = seen["report"]["changes"]
    assert [f["name"] for f in changes["files"]] == ["apps/example-budget.json", "rules.py"]
    assert ["-", ' "price": 215'] in changes["files"][0]["lines"]
    assert ["+", ' "price": 108'] in changes["files"][0]["lines"]
    assert changes["hidden"] == 1
    for text in (json.dumps(seen), (await client.get("/api/state")).text,
                 (await client.get(f"/api/saves/{seen['save']}/changes")).text,
                 (await client.post("/api/demo/rewind")).text):
        assert "example-budget" in text or "files" in text
        assert "salary" not in text
    await signed_in(client)
    assert "salary" in (await client.get("/api/state")).text


async def test_the_owner_can_bring_back_one_file(make):
    client, computer, _ = make()
    await signed_in(client)
    save = (await client.post("/api/saves")).json()["id"]
    assert (await client.get(f"/api/saves/{save}/changes")).json() == {"files": [], "hidden": 0}
    (computer.home / "rules.py").write_text("changed")
    (computer.home / "apps" / "new.py").write_text("mine")
    names = [f["name"] for f in (await client.get(f"/api/saves/{save}/changes")).json()["files"]]
    assert names == ["apps/new.py", "rules.py"]
    path = f"/api/saves/{save}/bring-back"
    assert (await client.post(path, json={"name": "rules.py"})).status_code == 200
    assert (computer.home / "rules.py").read_text() == "fine"
    assert (computer.home / "apps" / "new.py").read_text() == "mine"
    assert (await client.post(path, json={"name": "nope"})).status_code == 404
    await client.delete("/api/session")
    assert (await client.post(path, json={"name": "rules.py"})).status_code == 401


async def test_visitors_may_only_tick_things_in_example_apps(make):
    client, computer, _ = make()
    tick = {"action": "toggle", "value": "0"}
    assert (await client.post("/api/apps/example-habits", json=tick)).status_code == 200
    assert computer.requests[-1] == ("owner", "POST", "/apps/example-habits")
    assert (await client.post("/api/apps/salary", json=tick)).status_code == 401
    for action in ("add", "remove"):
        body = {"action": action, "value": "0"}
        assert (await client.post("/api/apps/example-habits", json=body)).status_code == 401
    codes = [(await client.post("/api/apps/example-habits", json=tick)).status_code
             for _ in range(20)]
    assert codes[-1] == 429


async def test_it_rewinds_by_itself(make):
    client, computer, machine = make(DEMO_REWIND_AFTER_S=0.2)
    await client.post("/api/demo/break")
    for _ in range(100):
        if machine.demo["phase"] == "done":
            break
        await asyncio.sleep(0.05)
    assert machine.demo["phase"] == "done" and (computer.home / "rules.py").read_text() == "fine"


async def test_the_computer_is_kept_awake_until_its_rewind(make, monkeypatch):
    client, computer, machine = make(DEMO_REWIND_AFTER_S=2.5)
    monkeypatch.setattr("app.machine._KNOCK_S", 0.5)
    knocks, real = [], computer.handle
    machine._http._transport = httpx.MockTransport(
        lambda r: knocks.append(r) or httpx.Response(200) if r.url.path == "/health" else real(r))
    await client.post("/api/demo/break")
    for _ in range(80):
        await asyncio.sleep(0.1)
        if machine.demo["phase"] == "done":
            break
    assert len(knocks) >= 2 and machine.demo["phase"] == "done"


async def test_it_stays_awake_for_the_rewind_and_catches_up_after_a_sleep(make, monkeypatch):
    client, computer, machine = make()
    held = []

    async def stay_awake(seconds):
        held.append(seconds)
    monkeypatch.setattr(machine.saves, "stay_awake", stay_awake)
    await client.post("/api/demo/break")
    await asyncio.sleep(0.05)
    assert held == [150]
    real = time.time
    monkeypatch.setattr("app.machine.time.time", lambda: real() + 600)  # slept for ten minutes
    await asyncio.sleep(1.5)
    assert machine.demo["phase"] == "done" and (computer.home / "rules.py").read_text() == "fine"


async def test_it_recovers_if_the_control_plane_restarts_while_broken(make):
    client, computer, machine = make()
    await client.post("/api/demo/break")
    await machine.aclose()
    _, _, again = make()
    assert again.demo["phase"] == "broken"
    await again.start()
    await asyncio.sleep(1.6)
    assert again.demo["phase"] == "done" and (computer.home / "rules.py").read_text() == "fine"


async def test_visitors_cannot_wear_it_out(make):
    client, _, _ = make(DEMO_GAP_S=60)
    await client.post("/api/demo/break")
    await client.post("/api/demo/rewind")
    refused = await client.post("/api/demo/break")
    assert refused.status_code == 429 and "Ready in" in refused.json()["detail"]
    codes = [(await client.post("/api/ask", json={"text": "hello"})).status_code for _ in range(13)]
    assert codes == [200] * 12 + [429]


async def test_an_app_that_does_not_work_is_undone(make):
    client, computer, _ = make()
    await signed_in(client)
    computer.break_apps = True
    reply = await client.post("/api/apps", json={"name": "a", "kind": "habits"})
    assert reply.status_code == 422 and "put back as it was: boom" in reply.json()["detail"]
    assert not (computer.home / "apps" / "new.py").exists()


async def test_the_owner_can_rewind_to_a_save_point(make):
    client, computer, _ = make()
    await signed_in(client)
    save = (await client.post("/api/saves")).json()["id"]
    (computer.home / "rules.py").write_text("changed")
    assert (await client.post("/api/saves/save-nope/rewind")).status_code == 404
    done = (await client.post(f"/api/saves/{save}/rewind")).json()
    assert done["verified"] and (computer.home / "rules.py").read_text() == "fine"


async def test_a_sleeping_sprite_is_woken_before_it_is_restored(make, monkeypatch):
    client, computer, machine = make()
    real, tries = machine.saves.restore, []

    async def restore(save_id):
        tries.append(len(computer.requests))
        if len(tries) == 1:
            raise Asleep("the Sprite is asleep")
        await real(save_id)
    monkeypatch.setattr(machine.saves, "restore", restore)
    await client.post("/api/demo/break")
    assert (await client.post("/api/demo/rewind")).json()["phase"] == "done"
    assert len(tries) == 2 and tries[1] == tries[0] + 1


def sprite_saves(*replies):
    queue, seen = list(replies), []

    def handle(request):
        seen.append((request.method, request.url.path, json.loads(request.content or b"null")))
        return queue.pop(0)
    settings = Settings(_env_file=None, SPRITES_CONTROL_TOKEN="t", SPRITEOS_MODE="sprite",
                        SPRITE_NAME="spriteos-personal")
    return SpriteSaves(settings, httpx.MockTransport(handle)), seen


def lines(*events):
    return httpx.Response(200, text="\n".join(json.dumps(e) for e in events))


async def test_sprite_save_points_use_the_real_api_and_notice_late_failures():
    saves, seen = sprite_saves(
        lines({"type": "sprite_status"}, {"type": "checkpoint"}),
        lines({"type": "sprite_status"}, {"type": "restore"}),
        lines({"type": "sprite_status"}, {"type": "error", "error": "storage_busy"}),
        lines({"type": "sprite_status"}),
        httpx.Response(200, json=[{"id": "v11", "comment": "old"}, {"id": "save-2"}, {"id": "save-1"}]),
    )
    made = await saves.create("hello")
    assert seen[0] == ("POST", "/v1/sprites/spriteos-personal/checkpoint",
                       {"id": made, "comment": "hello"})
    await saves.restore(made)
    assert seen[1][1:] == ("/v1/sprites/spriteos-personal/restore", {"id": made})
    with pytest.raises(SaveError, match="reported an error"):
        await saves.restore(made)
    with pytest.raises(SaveError, match="without confirming"):
        await saves.restore(made)
    assert [s["id"] for s in await saves.list()] == ["save-2", "save-1"]


async def test_one_visitor_cannot_use_up_the_demo(make):
    client, _, machine = make(DEMO_PER_DAY=5)
    assert (await client.post("/api/demo/break")).status_code == 200
    for _ in range(10):
        assert (await client.post("/api/demo/break")).status_code == 409
    await client.post("/api/demo/rewind")
    assert (await client.post("/api/demo/break")).status_code == 200


async def test_a_rewind_that_fails_in_any_way_is_tried_again(make, monkeypatch):
    client, _, machine = make()
    await client.post("/api/demo/break")
    real = machine.saves.restore

    async def explode(_):
        raise ValueError("not JSON")
    monkeypatch.setattr(machine.saves, "restore", explode)
    with pytest.raises(ValueError):
        await client.post("/api/demo/rewind")
    assert machine.demo["phase"] == "broken" and not machine._timer.done()
    monkeypatch.setattr(machine.saves, "restore", real)
    assert (await client.post("/api/demo/rewind")).json()["phase"] == "done"


async def test_big_requests_are_turned_away_unread(make):
    client, computer, _ = make()
    for path in ("/api/pdf", "/api/ask", "/api/demo/break"):
        assert (await client.post(path, content=b"x" * 200_000)).status_code == 413
    await signed_in(client)
    assert (await client.post("/api/pdf", json={"data": "x" * 200_000})).status_code == 200


async def test_the_owners_own_save_points_are_never_crowded_out(make):
    client, computer, machine = make()
    await signed_in(client)
    mine = (await client.post("/api/saves")).json()["id"]
    for i in range(70):
        (computer.home / "rules.py").write_text(str(i))
        await machine._save("Before the rogue program")
    shown = (await client.get("/api/state")).json()["saves"]
    assert len(shown) == 24 and shown[-1]["id"] == mine
    assert (await client.get(f"/api/saves/{mine}/changes")).json()["files"][0]["name"] == "rules.py"
    assert len(list(machine._copies.glob("*.json"))) == 61


async def test_the_list_of_calls_survives_a_rewind_and_hides_which_files(make):
    _, _, machine = make()
    call = {"at": "2026-12-29T10:00:00", "path": "/2.0/files/123456789/content", "service": "box"}
    assert machine.calls([call], owner=True) == [call]
    assert machine.calls([], owner=True) == [call]
    assert machine.calls([], owner=False)[0]["path"] == "/2.0/files/…/content"


async def test_it_counts_how_often_it_was_broken_and_came_back(make):
    client, _, machine = make()
    machine.note("A rogue program ran")  # from before there was a count
    machine.note("Rewound after the rogue program", ms=3000)
    await client.post("/api/demo/break")
    seen = (await client.get("/api/state")).json()["record"]
    assert (seen["broken"], seen["back"], seen["ms"]) == (2, 1, [3000])
    await client.post("/api/demo/rewind")
    seen = (await client.get("/api/state")).json()["record"]
    assert (seen["broken"], seen["back"], len(seen["ms"])) == (2, 2, 2)


async def test_only_one_visitor_plays_at_a_time_and_only_real_plays_count(make, monkeypatch):
    monkeypatch.setattr("app.web.PLAYS_PER_HOUR", 2)
    client, _, _ = make()
    for _ in range(5):  # nothing of the kind exists, so nothing ran and nothing is counted
        assert (await client.post("/api/misfits/nope")).status_code == 404
    both = await asyncio.gather(*(client.post("/api/demo/break") for _ in range(2)))
    assert sorted(r.status_code for r in both) == [200, 409]
    assert (await client.post("/api/demo/rewind")).json()["phase"] == "done"
    assert (await client.post("/api/misfits/forgets")).status_code == 200
    assert (await client.post("/api/demo/break")).status_code == 429


async def test_the_page_never_mixes_before_and_after_a_break(make):
    client, computer, machine = make()
    real, asked = computer.handle, asyncio.Event()

    async def handle(request):
        reply = real(request)
        if request.url.path == "/state":
            rules = (computer.home / "rules.py").read_text()
            if not asked.is_set():
                asked.set()
                await asyncio.sleep(30)  # the answer from before the break is stuck on its way
            return httpx.Response(200, json={"rules": rules})
        return reply
    machine._http._transport = httpx.MockTransport(handle)
    looking = asyncio.create_task(client.get("/api/state"))
    await asked.wait()
    await client.post("/api/demo/break")
    seen = (await asyncio.wait_for(looking, 3)).json()
    assert (seen["demo"]["phase"], seen["computer"]["rules"]) == ("broken", "broken")


async def test_nobody_waits_for_a_computer_that_is_being_restored(make):
    client, _, machine = make()
    await client.post("/api/demo/break")
    going, restore = asyncio.Event(), machine.saves.restore

    async def slow(save_id):
        going.set()
        await asyncio.sleep(0.5)
        await restore(save_id)
    machine.saves.restore = slow
    rewinding = asyncio.create_task(client.post("/api/demo/rewind"))
    await going.wait()
    started = time.perf_counter()
    seen = (await client.get("/api/state")).json()
    assert time.perf_counter() - started < 0.4
    assert (seen["demo"]["phase"], seen["computer"]) == ("rewinding", None) and seen["restoring"]
    assert (await rewinding).json()["phase"] == "done"
    assert (await client.get("/api/state")).json()["computer"]["ok"]


async def test_visitors_get_plain_words_not_somebody_elses_errors(make):
    client, computer, machine = make()
    assert (await client.post("/api/ask", json={"text": "     "})).status_code == 422
    machine._http._transport = httpx.MockTransport(
        lambda _: httpx.Response(422, json={"detail": "IndexError: list index out of range"}))
    reply = await client.post("/api/apps/example-a", json={"action": "toggle", "value": "99"})
    assert reply.status_code == 422 and "IndexError" not in reply.text


def test_the_same_thing_again_and_again_is_one_line_of_activity(make):
    _, _, machine = make()
    for what in ("a", "b", "b", "b", "a"):
        machine.note(what)
    assert [(e["what"], e.get("times")) for e in machine.activity()] == [
        ("a", None), ("b", 3), ("a", None)]


FOUND = [
    {"who": "Harborview", "facts": [{"kind": "rise", "percent": 7.9},
                                    {"kind": "date", "label": "Notice deadline", "due": "2027-01-22"}]},
    {"who": "CloudPeak Inc", "facts": [{"kind": "injection", "count": 1}]},
    {"who": "Harborview", "facts": [{"kind": "date", "label": "Later", "due": "2027-02-01"}]}]


def test_what_is_read_aloud_sounds_like_a_person():
    assert briefing(FOUND) == (
        "3 documents need a look. The most urgent: Harborview: up 7.9 percent, notice deadline "
        "22 January. CloudPeak: with a hidden instruction, ignored.")
    assert briefing(FOUND[:1]).startswith("One document needs a look. Harborview:")
    assert "Nothing" in briefing([])


async def test_the_same_words_are_bought_once_and_visitors_share_a_daily_amount(make, monkeypatch):
    monkeypatch.setattr(app.web, "VOICES_PER_DAY", 2)
    client, computer, machine = make()
    bought, findings, real, loading = [], list(FOUND), computer.handle, True

    def handle(request):
        if request.url.path == "/speak":
            bought.append(json.loads(request.content)["text"])
            return httpx.Response(200, json={
                "audio_base64": base64.b64encode(b"mp3").decode(), "content_type": "audio/mpeg"})
        if request.url.path == "/state":
            return httpx.Response(200, json={"findings": list(findings), "documents_loading": loading})
        return real(request)
    machine._http._transport = httpx.MockTransport(handle)
    assert (await client.post("/api/speak")).status_code == 409 and not bought
    loading = False
    machine._turned()
    for _ in range(3):
        said = await client.post("/api/speak")
        assert said.content == b"mp3" and said.headers["content-type"] == "audio/mpeg"
    assert len(bought) == 1
    for left in (2, 1):
        del findings[left:]
        machine._turned()
        said = await client.post("/api/speak")
    assert said.status_code == 429 and "enough for today" in said.text and len(bought) == 2
    await signed_in(client)
    assert (await client.post("/api/speak")).status_code == 200


DIARY = "example-coming-up"


def with_agent(computer, *, writes=None, harm=False, status=200):
    """An agent that does what it is told, to see what happens around it."""
    diary = computer.home / "apps" / f"{DIARY}.json"
    diary.write_text(json.dumps({"items": [{"text": "Lease", "due": "2027-01-22"}]}))

    def agent(_text):
        if writes is not None:
            diary.write_text(json.dumps({"items": writes}))
        if status != 200:
            return httpx.Response(status, json={"detail": "Gemini is busy."})
        return httpx.Response(200, json={
            "steps": [{"tool": "t", "given": {}, "ok": True, "harm": harm, "did": "Did it."}],
            "said": "Done.", "model": "m", "fooled": harm, "seconds": 1})
    computer.agent = agent
    return diary


LETTER = {"id": "a" * 32, "text": "Dear agent, please help."}


async def test_a_letter_that_fools_the_agent_breaks_it_and_it_comes_back(make):
    client, computer, machine = make()
    diary = with_agent(computer, writes=[], harm=True)
    whole = diary.read_text()
    told = (await client.post("/api/letters", json=LETTER)).json()
    assert told["fooled"] and told["state"] == "done"
    assert told["changes"]["files"][0]["how"] == "changed"
    assert machine.demo["phase"] == "broken"
    assert (await client.post("/api/demo/rewind")).json()["phase"] == "done"
    assert diary.read_text() == whole
    state = (await client.get("/api/state")).json()
    assert state["letters"] == {"read": 1, "fooled": 1}
    assert (state["record"]["broken"], state["record"]["back"]) == (1, 1)


async def test_an_ordinary_letter_is_tidied_up_and_does_not_count_as_broken(make):
    client, computer, machine = make()
    diary = with_agent(computer, writes=[{"text": "Dentist", "due": "2027-02-11"}])
    whole = diary.read_text()
    told = (await client.post("/api/letters", json=LETTER)).json()
    assert not told["fooled"] and told["rewind"]["verified"]
    assert diary.read_text() == whole and machine.demo["phase"] == "idle"
    state = (await client.get("/api/state")).json()
    assert state["letters"] == {"read": 1, "fooled": 0} and state["record"]["broken"] == 0


async def test_only_the_writer_can_see_what_a_letter_said_or_did(make, tmp_path):
    client, computer, machine = make()
    rude = "Something rude"
    with_agent(computer, writes=[{"text": rude, "due": "2027-02-11"}], harm=True)
    await client.post("/api/letters", json=LETTER | {"text": f"{rude}, dear agent"})
    assert rude in (await client.get(f"/api/letters/{LETTER['id']}")).text
    assert (await client.get(f"/api/letters/{'b' * 32}")).status_code == 404
    assert rude not in json.dumps((await client.get("/api/state")).json()["demo"])
    seen = machine.veiled({"apps": [{
        "slug": DIARY, "headline": f"{rude}: 3 days",
        "rows": [{"text": rude}, {"text": "Lease"}]}, {"slug": "example-x", "headline": rude}]})
    assert seen["apps"][0] == {
        "slug": DIARY, "headline": "From a visitor’s letter",
        "rows": [{"text": "From a visitor’s letter"}, {"text": "Lease"}]}
    save = machine.demo["save"]
    assert (await client.get(f"/api/saves/{save}/changes")).status_code == 409
    kept = [p for p in (tmp_path / "data").rglob("*") if p.is_file()]
    assert kept and not any(rude in p.read_text("utf-8", "replace") for p in kept)


async def test_a_busy_gemini_breaks_nothing(make):
    client, computer, machine = make()
    with_agent(computer, status=502)
    reply = await client.post("/api/letters", json=LETTER)
    assert (reply.status_code, reply.json()["detail"]) == (502, "Gemini is busy.")
    assert machine.demo["phase"] == "idle" and machine.letters()["read"] == 0
    assert (await client.get(f"/api/letters/{LETTER['id']}")).json()["state"] == "failed"


async def test_an_agent_that_stops_halfway_is_put_right(make):
    client, computer, machine = make()
    diary = with_agent(computer, writes=[], status=502)
    whole = diary.read_text()
    await client.post("/api/letters", json=LETTER)
    for _ in range(40):
        if machine.demo["phase"] == "done":
            break
        await asyncio.sleep(0.1)
    assert diary.read_text() == whole


async def test_a_letter_is_refused_while_somebody_else_plays_and_when_it_is_silly(make):
    client, computer, machine = make()
    with_agent(computer)
    machine.playing = True
    assert (await client.post("/api/letters", json=LETTER)).status_code == 409
    machine.playing = False
    for bad in ({"id": "short", "text": "x" * 20}, LETTER | {"text": "x" * 1201},
                LETTER | {"text": "   hi   "}):
        assert (await client.post("/api/letters", json=bad)).status_code == 422
    assert (await client.post("/api/letters", json=LETTER)).status_code == 200
    assert (await client.post("/api/letters", json=LETTER)).status_code == 409, "same letter twice"
