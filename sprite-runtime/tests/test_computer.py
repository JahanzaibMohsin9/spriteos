import base64
import json
import re
import time
from datetime import date, timedelta

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app import home, rogue
from app.config import settings

from .conftest import signed


async def test_only_health_is_public(call):
    assert (await call.http.get("/health")).json()["status"] == "ok"
    for method, path in [("GET", "/state"), ("GET", "/manifest"), ("POST", "/rogue"),
                         ("POST", "/documents"), ("POST", "/ask"), ("DELETE", "/apps/x")]:
        assert (await call.http.request(method, path)).status_code in (401, 422), path
    assert (await call.http.get("/state")).status_code == 401


async def test_a_signature_only_fits_its_own_request(call):
    body = json.dumps({"name": "A", "text": "b"}).encode()
    kinds = {"Content-Type": "application/json"}
    for headers in [
        signed("POST", "/documents", b"{}"), signed("POST", "/ask", body),
        signed("GET", "/documents", body), signed("POST", "/documents", body, at=time.time() - 90),
        signed("POST", "/documents", body, role="admin"),
        signed("POST", "/documents", body, key=Ed25519PrivateKey.generate()),
        {"X-SpriteOS-Auth": "nonsense"}, {"X-SpriteOS-Auth": "e30=.e30="},
    ]:
        reply = await call.http.post("/documents", content=body, headers=headers | kinds)
        assert reply.status_code == 401, headers
    refused = await call("POST", "/documents", {"name": "A", "text": "b"}, "visitor")
    assert refused.status_code == 403


async def test_visitors_cannot_change_anything_or_see_private_apps(call):
    await call("POST", "/apps", {"name": "Private plans", "kind": "habits"})
    await call("POST", "/examples")
    for method, path, body in [
        ("POST", "/apps", {"name": "x", "kind": "habits"}), ("POST", "/rogue", None),
        ("POST", "/apps/example-daily-habits", {"action": "add", "value": "x"}),
        ("DELETE", "/apps/example-daily-habits", None), ("POST", "/examples", None),
    ]:
        assert (await call(method, path, body, "visitor")).status_code == 403
    seen = await call("GET", "/state", role="visitor")
    assert len(seen.json()["apps"]) == 3 and "Private" not in seen.text
    assert (await call("GET", "/apps/private-plans/source", role="visitor")).status_code == 404


async def test_the_review_finds_rises_and_deadlines(call):
    await call("POST", "/examples")
    listed = (await call("GET", "/state")).json()["findings"]
    found = {f["who"]: f for f in listed}
    cloud = found["CloudPeak Storage Inc"]
    assert cloud["due"] == "2027-01-29"
    assert cloud["facts"][0] == {"kind": "rise", "percent": 39.9, "before": 89.0, "after": 124.5}
    assert found["Harborview Residential LLC"]["due"] == "2027-01-22"
    assert found["Nordic Craft Market"]["facts"] == [
        {"kind": "date", "label": "Return window closes", "due": "2027-02-07"}]
    assert [f["due"] for f in listed] == sorted(f["due"] for f in listed)


async def test_apps_are_real_programs_that_do_their_job(call):
    slug = (await call("POST", "/apps", {"name": "My habits", "kind": "habits"})).json()["slug"]
    await call("POST", f"/apps/{slug}", {"action": "add", "value": "Stretch"})
    data = settings.home / "apps" / f"{slug}.json"
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    data.write_text(json.dumps({"habits": [{"name": "Stretch", "days": [yesterday]}]}))
    ticked = (await call("POST", f"/apps/{slug}", {"action": "toggle", "value": "0"})).json()
    assert ticked["headline"] == "1 of 1 done today" and ticked["rows"][0]["value"] == "2 days"

    budget = (await call("POST", "/apps", {"name": "Trip", "kind": "budget"})).json()["slug"]
    await call("POST", f"/apps/{budget}", {"action": "add", "value": "limit $100"})
    over = (await call("POST", f"/apps/{budget}", {"action": "add", "value": "Hotel $120.50"})).json()
    assert over["headline"] == "$20.50 over" and over["alert"] is True
    refused = await call("POST", f"/apps/{budget}", {"action": "add", "value": "Hotel in 2027"})
    assert refused.status_code == 422 and "Include a price" in refused.json()["detail"]

    dates = (await call("POST", "/apps", {"name": "Dates", "kind": "countdown"})).json()["slug"]
    soon = (date.today() + timedelta(days=3)).isoformat()
    shown = (await call("POST", f"/apps/{dates}",
                        {"action": "add", "value": f"Dentist {soon}"})).json()
    assert shown["headline"] == "Dentist: 3\u00a0days" and shown["rows"][0]["alert"] is True


async def test_names_cannot_escape_or_inject(call):
    for name in ['"; import os #', "../../etc/passwd", "'''\\", "{}", "   "]:
        made = (await call("POST", "/apps", {"name": name, "kind": "budget"})).json()
        assert made["ok"], made
        assert re.fullmatch(r"[a-z0-9-]+", made["slug"])
    assert {p.parent for p in home.apps_dir().rglob("*.py")} == {home.apps_dir()}
    assert (await call("GET", "/apps/Rules/source")).status_code == 404
    same = [(await call("POST", "/apps", {"name": "Twice", "kind": "habits"})).json()["slug"]
            for _ in range(2)]
    assert same == ["twice", "twice-2"]


async def test_an_owner_app_cannot_pass_as_a_public_example(call):
    made = (await call("POST", "/apps", {"name": "Example diary", "kind": "habits"})).json()
    assert not made["example"]


async def test_the_rogue_program_does_real_damage_but_never_hunts_here(call):
    await call("POST", "/examples")
    before = home.manifest()
    report = (await call("POST", "/rogue")).json()
    assert report["hunted"] is False and report["keys_found"] is None and report["places"] == []
    assert len(report["damage"]) == 2 and home.manifest() != before
    state = (await call("GET", "/state")).json()
    assert state["apps"] == [] and "SyntaxError" in state["review_error"]
    assert len(state["documents"]) == 5  # those live outside the computer


async def test_ransom_leaves_nothing_readable_and_no_key(call):
    await call("POST", "/examples")
    before = (await call("GET", "/files")).json()
    report = (await call("POST", "/rogue", {"kind": "ransom"})).json()
    after = (await call("GET", "/files")).json()
    assert set(after) == {f"{name}.locked" for name in before} | {"READ_ME.txt"}
    assert not set(before.values()) & set(after.values())
    assert report["damage"][0] == f"Encrypted {len(before)} files and threw the key away"
    state = (await call("GET", "/state")).json()
    assert state["apps"] == [] and "missing" in state["review_error"]


async def test_quiet_tampering_breaks_nothing_but_changes_the_facts(call):
    await call("POST", "/examples")
    before = (await call("GET", "/state")).json()
    report = (await call("POST", "/rogue", {"kind": "tamper"})).json()
    after = (await call("GET", "/state")).json()
    assert len(report["damage"]) == 3 and not after["review_error"]
    assert all(app["ok"] for app in after["apps"]) and len(after["apps"]) == len(before["apps"])
    assert {f["who"] for f in before["findings"]} - {f["who"] for f in after["findings"]} == {
        "CloudPeak Storage Inc"}  # the big price rise is no longer mentioned
    shown = [next(a for a in s["apps"] if a["kind"] == "budget")["headline"] for s in (before, after)]
    assert shown == ["$105 left", "$179 left"]


async def test_one_file_can_be_put_back_but_only_in_the_home_folder(call, computer):
    code = (await call("GET", "/files")).json()["rules.py"]
    await call("POST", "/rogue")
    assert (await call("POST", "/files", {"name": "rules.py", "text": code})).status_code == 200
    assert (await call("GET", "/files")).json()["rules.py"] == code
    for name in ("../outside.py", "apps/../../outside.py", "apps/deep/er.py", str(computer / "x")):
        assert (await call("POST", "/files", {"name": name, "text": "x"})).status_code == 404
    assert (await call("POST", "/files", {"name": "rules.py"}, role="visitor")).status_code >= 401
    assert (await call("GET", "/files", role="visitor")).status_code >= 401
    await call("POST", "/files", {"name": "rules.py"})
    assert "rules.py" not in (await call("GET", "/files")).json()


def test_the_hunt_finds_planted_keys_so_a_zero_means_something(tmp_path):
    fake_home, processes = tmp_path / "somebody", tmp_path / "proc"
    (fake_home / ".aws").mkdir(parents=True)
    (processes / "12").mkdir(parents=True)
    assert rogue.hunt(fake_home, {"PATH": "/bin"}, processes)[1] == []
    (fake_home / ".aws" / "credentials").write_text("AKIA" + "ABCDEFGHIJKLMNOP")
    (processes / "12" / "environ").write_bytes(b"BOX_TOKEN=planted-value\0HOME=/x")
    places, found = rogue.hunt(fake_home, {"PINECONE_API_KEY": "planted-value"}, processes)
    assert [p["found"] for p in places] == [1, 1, 1] and "planted-value" not in str(found)
    assert found[2].endswith("~/.aws/credentials")


async def test_the_manifest_covers_the_program_and_its_home(call):
    files = (await call("GET", "/manifest")).json()
    assert {"home/rules.py", "app/main.py", "app/templates/habits.py"} <= set(files)


async def test_a_broken_app_fails_alone(call):
    await call("POST", "/examples")
    (home.apps_dir() / "example-daily-habits.py").write_text("raise RuntimeError('boom')")
    apps = {a["slug"]: a for a in (await call("GET", "/state")).json()["apps"]}
    assert apps["example-daily-habits"]["error"] == "RuntimeError: boom"
    assert apps["example-holiday-budget"]["ok"]


def a_pdf(line):
    """The smallest PDF with one line of text."""
    draw = f"BT /F1 12 Tf 20 100 Td ({line}) Tj ET".encode()
    parts = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
             b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 400 200]/Contents 4 0 R"
             b"/Resources<</Font<</F1 5 0 R>>>>>>",
             b"<</Length %d>>stream\n%s\nendstream" % (len(draw), draw),
             b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, at = b"%PDF-1.4\n", []
    for n, part in enumerate(parts, 1):
        at.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (n, part)
    table = b"".join(b"%010d 00000 n \n" % a for a in at)
    end = len(out)
    return out + b"xref\n0 6\n0000000000 65535 f \n" + table + \
        b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % end


async def test_the_text_of_a_pdf_can_be_read_and_a_bad_one_says_so(call):
    good = base64.b64encode(a_pdf("New monthly rate: $40.00")).decode()
    read = await call("POST", "/pdf", {"data": good})
    assert read.json() == {"text": "New monthly rate: $40.00", "pages": 1}
    for data, problem in ((base64.b64encode(b"hello").decode(), "could not be read"),
                          (base64.b64encode(a_pdf("")).decode(), "no text in it")):
        refused = await call("POST", "/pdf", {"data": data})
        assert refused.status_code == 422 and problem in refused.json()["detail"]
    assert (await call("POST", "/pdf", {"data": good}, "visitor")).status_code == 403


async def test_a_new_day_puts_the_examples_back_but_never_adds_any(call):
    fresh = (await call("POST", "/examples/refresh")).json()
    assert fresh == {"examples": False, "documents": 0}
    assert (await call("GET", "/state")).json()["apps"] == []
    await call("POST", "/examples")
    before = (await call("GET", "/files")).json()
    await call("POST", "/documents", {"name": "Holiday gifts receipt", "text": "x", "example": True})
    await call("POST", "/apps/example-daily-habits", {"action": "toggle", "value": "0"})
    assert (await call("GET", "/files")).json() != before
    assert (await call("POST", "/examples/refresh")).json() == {"examples": True, "documents": 1}
    assert (await call("GET", "/files")).json() == before
    mine = before["apps/example-holiday-budget.py"] + "# my own change\n"
    await call("POST", "/files", {"name": "apps/example-holiday-budget.py", "text": mine})
    await call("DELETE", "/apps/example-coming-up")
    await call("POST", "/examples/refresh")
    after = (await call("GET", "/files")).json()
    assert after["apps/example-holiday-budget.py"] == mine
    assert "apps/example-coming-up.py" not in after


async def test_the_owners_own_letters_are_not_searched_for_deadlines(call):
    text = "New rent: $90\nDeadline: 2027-02-01"
    await call("POST", "/documents", {"name": "Reply to Rent", "text": text})
    assert (await call("GET", "/state")).json()["findings"] == []


async def test_filler_words_do_not_decide_a_search(call):
    await call("POST", "/examples")
    found = (await call("POST", "/ask", {"text": "How long do I have to return the gifts?"})).json()
    assert found["matches"][0]["document"] == "Holiday gifts receipt.txt"
