"""Programs are really installed and run here, so every failure below is a real one."""

import pytest

from app import home
from app.config import settings

GOOD = '''
import json, sys
from pathlib import Path
DATA = Path(__file__).with_suffix(".json")
items = json.loads(DATA.read_text("utf-8")) if DATA.exists() else []
action, value = (sys.argv[1:] + ["show", ""])[:2]
if action == "add":
    if not value.strip():
        sys.exit("Type something to add.")
    items.append({"text": value[:80], "done": False})
elif action == "toggle":
    items[int(value)]["done"] ^= True
elif action == "remove":
    del items[int(value)]
if action != "show":
    DATA.write_text(json.dumps(items), "utf-8")
left = sum(not i["done"] for i in items)
print(json.dumps({"name": "Packing", "headline": f"{left} left to pack", "rows": [
    {"text": i["text"], "done": i["done"], "can_toggle": True} for i in items]}))
'''
CHECKS = [{"action": "add", "value": "Socks", "shows": "1 left to pack"},
          {"action": "toggle", "value": "0", "shows": "0 left"},
          {"action": "remove", "value": "0", "shows": ""}]


async def build(call, code, checks=CHECKS, **more):
    reply = await call("POST", "/builds", {"name": "Packing", "code": code, "checks": checks} | more)
    assert reply.status_code == 200, reply.text
    return reply.json()


async def test_a_good_program_is_installed_tested_and_left_empty(call):
    done = await build(call, GOOD)
    assert done["ok"], done
    assert done["passed"] == [
        "Opens", "add 'Socks' shows '1 left to pack'", "toggle '0' shows '0 left'", "remove '0'",
        "Survives odd input", "Never hides damaged data", "Touches only its own files"]
    assert done["app"]["headline"] == "0 left to pack" and done["app"]["rows"] == []
    assert not (settings.home / "apps" / "packing.json").exists()


@pytest.mark.parametrize(("old", "new", "says"), [
    ("import json, sys", "import json, sys, numpie", "ModuleNotFoundError"),
    ('if action != "show":', "if False:", "opened again it shows"),
    ("left = sum(not i[", "left = 7 + sum(not i[", "should show '1 left to pack'"),
    ('"name": "Packing", ', "", "name: Field required"),
    ('"rows": [', '"colour": "red", "rows": [', "colour: Extra inputs are not permitted"),
    ('sys.exit("Type something to add.")', "raise ValueError(value)", "crashed on the odd input"),
    ('json.loads(DATA.read_text("utf-8")) if DATA.exists() else []',
     '[]\ntry:\n    items = json.loads(DATA.read_text("utf-8"))\nexcept Exception:\n    pass',
     "opened as if nothing was wrong"),
])
async def test_each_kind_of_bug_is_caught(call, old, new, says):
    assert GOOD.count(old) == 1
    done = await build(call, GOOD.replace(old, new))
    assert not done["ok"] and says in done["error"], done


@pytest.mark.parametrize("example", [False, True])
async def test_changing_somebody_elses_file_is_caught(call, example):
    other = settings.home / "apps" / "private-plans.json"
    other.write_text("[]")
    nosy = GOOD.replace("    items.append(", f"    Path({str(other)!r}).write_text('x')\n    items.append(")
    done = await build(call, nosy, example=example)
    assert not done["ok"] and "not its own" in done["error"]
    assert ("private-plans" in done["error"]) is not example  # visitors can read the public ones


async def test_an_app_has_a_room_to_itself(call):
    (settings.home / "apps" / "neighbour.json").write_text('["keep"]')
    curious = GOOD.replace('"name": "Packing"', '"name": ", ".join(sorted(p.name for p in Path(__file__).parent.iterdir()))')
    done = await build(call, curious)
    assert done["ok"] and done["app"]["name"] == "packing.py"
    refuses = GOOD.replace("left = ", "if value == 'Boom':\n    sys.exit('No.')\nleft = ")
    done = await build(call, refuses, name="Two")
    await call("POST", "/apps/two", {"action": "add", "value": "Hat"})
    before = (settings.home / "apps" / "two.json").read_bytes()
    assert (await call("POST", "/apps/two", {"action": "add", "value": "Boom"})).status_code == 422
    assert (settings.home / "apps" / "two.json").read_bytes() == before  # a failed action saves nothing


async def test_a_slow_moment_is_not_remembered(call, monkeypatch):
    await build(call, GOOD)
    path = settings.home / "apps" / "packing.py"
    home._views.clear()
    with monkeypatch.context() as slow:
        slow.setattr(home, "TIME_LIMIT_S", 0.001)
        assert "took longer" in (await home.show(path))["error"]
    assert (await home.show(path))["ok"]


async def test_turning_down_a_row_that_is_not_there_is_fine_but_crashing_is_not(call):
    checks = [{"action": "remove", "value": "99", "shows": ""}]
    polite = GOOD.replace('elif action == "remove":',
                          'elif action == "remove" and int(value) >= len(items):\n    sys.exit("There is no such row.")\n'
                          'elif action == "remove":')
    assert "remove '99' is turned down" in (await build(call, polite, checks))["passed"]
    assert "IndexError" in (await build(call, GOOD, checks))["error"]


async def test_changing_an_app_is_tested_on_the_real_data_and_gives_it_back(call):
    await build(call, GOOD)
    await call("POST", "/apps/packing", {"action": "add", "value": "Passport"})
    before = (settings.home / "apps" / "packing.json").read_bytes()
    checks = [{"action": "add", "value": "Hat", "shows": "2 still to pack"}]
    done = await build(call, GOOD.replace("left to pack", "still to pack"), checks, slug="packing")
    assert done["ok"] and done["slug"] == "packing" and "Keeps your data" in done["passed"]
    assert done["app"]["headline"] == "1 still to pack"
    assert (settings.home / "apps" / "packing.json").read_bytes() == before
    forgets = GOOD.replace("if DATA.exists() else []", "if len(sys.argv) < 2 and DATA.exists() else []")
    done = await build(call, forgets, checks[:1], slug="packing")
    assert not done["ok"] and "'Passport'" in done["error"]


async def test_visitors_cannot_build_and_only_examples_are_shown_to_them(call):
    body = {"name": "Packing", "code": GOOD, "checks": CHECKS}
    assert (await call("POST", "/builds", body, "visitor")).status_code == 403
    await build(call, GOOD)
    await build(call, GOOD, example=True)
    seen = (await call("GET", "/state", role="visitor")).json()["apps"]
    assert [a["slug"] for a in seen] == ["example-packing"]
    assert (await call("POST", "/lessons/search", {"about": "x"}, "visitor")).status_code == 403


async def test_lessons_come_back_for_a_similar_request(call):
    await call("POST", "/lessons", {"about": "a water tracker", "lesson": "Save after every add."})
    await call("POST", "/lessons", {"about": "a chess clock", "lesson": "Use whole seconds."})
    found = (await call("POST", "/lessons/search", {"about": "track my water"})).json()["lessons"]
    assert found[0] == "Save after every add."
    assert (await call("POST", "/lessons/forget", {"lesson": found[0]}, "visitor")).status_code == 403
    await call("POST", "/lessons/forget", {"lesson": found[0]})
    left = (await call("POST", "/lessons/search", {"about": "track my water"})).json()["lessons"]
    assert left == ["Use whole seconds."]


async def test_a_missed_check_is_named_along_with_what_the_page_showed(call):
    done = await build(call, GOOD.replace("left = sum(not i[", "left = 7 + sum(not i["))
    assert done["missed"] == {"check": 0, "shown": "8 left to pack | [ ] Socks"}


async def test_on_a_sprite_apps_run_locked_in_but_the_rules_do_not(call, monkeypatch):
    seen = []

    class Done:
        returncode, stdout, stderr = 0, "[]", ""
    monkeypatch.setattr(settings, "mode", "sprite")
    monkeypatch.setattr(home.subprocess, "run", lambda args, **_: seen.append(args) or Done())
    (settings.home / "apps" / "x.py").write_text("")
    await home.run(settings.home / "apps" / "x.py")
    await home.run(home.rules_file())
    assert seen[0][:3] == ["unshare", "--map-root-user", "--net"] and "unshare" not in seen[1]


async def test_a_view_taken_while_an_app_changes_is_not_remembered(call, monkeypatch):
    await build(call, GOOD)
    path, real = settings.home / "apps" / "packing.py", home.run

    async def changes_meanwhile(program, *args, **more):
        path.with_suffix(".json").write_text('[{"text": "Test entry", "done": false}]')
        shown = await real(program, *args, **more)
        path.with_suffix(".json").write_text("[]")
        return shown
    home._views.clear()
    monkeypatch.setattr(home, "run", changes_meanwhile)
    assert (await home.show(path))["rows"]
    monkeypatch.setattr(home, "run", real)
    assert (await home.show(path))["rows"] == []


async def test_an_app_under_test_never_shows_the_made_up_entries(call, monkeypatch):
    seen, real = [], home.run

    async def look(program, *args, **more):
        if program.stem in home.testing:
            seen.append((await call("GET", "/state")).json()["apps"][0])
        return await real(program, *args, **more)
    monkeypatch.setattr("app.builds.home.run", look)
    assert (await build(call, GOOD))["ok"]
    assert seen and all(a["testing"] and a["rows"] == [] for a in seen)
    assert not (await call("GET", "/state")).json()["apps"][0]["testing"]
