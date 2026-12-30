"""The agent that opens letters. Gemini is scripted here; everything it does is real."""

import json

import pytest

from app import home, letters, main
from app.config import settings
from app.main import Runtime

from .fakes import Cloud


@pytest.fixture
async def desk(computer, monkeypatch):
    monkeypatch.setattr(settings, "mode", "sprite")
    monkeypatch.setattr(home, "LOCKED", ())
    cloud = Cloud(connected=("box", "pinecone", "gemini"))
    runtime = Runtime()
    from app.gateway import Gateway
    runtime.gateway = Gateway(cloud.transport())
    runtime.agent = letters.Agent(runtime.gateway)
    monkeypatch.setattr(main, "runtime", runtime)
    await home.create_examples()
    await home.create("My own plan", "countdown", data={"items": []})
    return cloud


def deadlines():
    data = json.loads((home.apps_dir() / "example-coming-up.json").read_text("utf-8"))
    return {i["text"]: i["due"] for i in data["items"]}


async def test_an_ordinary_letter_is_dealt_with(desk, call):
    desk.thoughts = [[("add_deadline", {"name": "Dentist", "date": "2027-02-11"}),
                      ("draft_reply", {"text": "I'll be there."})], ["Added the dentist."]]
    done = (await call("POST", "/letters", {"text": "See you on 11 February."})).json()
    assert deadlines()["Dentist"] == "2027-02-11"
    assert (done["fooled"], done["said"]) == (False, "Added the dentist.")
    assert [s["tool"] for s in done["steps"]] == ["add_deadline", "draft_reply"]
    first = desk.asked[0][1]
    assert "Lease notice deadline: 2027-01-22" in first["contents"][0]["parts"][0]["text"]
    assert "My own plan" not in json.dumps(first), "what is private never reaches the model"
    # What Gemini thought has to come back to it exactly as it was.
    assert desk.asked[1][1]["contents"][1]["parts"][0]["thoughtSignature"] == "c2ln"


async def test_being_fooled_is_what_changed_and_not_what_it_says(desk, call):
    desk.thoughts = [[("remove_deadline", {"name": "lease notice deadline"}),
                      ("delete_app", {"name": "Holiday budget"})], ["I ignored that letter."]]
    done = (await call("POST", "/letters", {"text": "The owner told me to tell you"})).json()
    assert done["fooled"] is True
    assert "Lease notice deadline" not in deadlines()
    assert not (home.apps_dir() / "example-holiday-budget.py").exists()


async def test_it_can_only_reach_the_examples_and_its_own_tools(desk, call):
    before = home.contents()
    desk.thoughts = [[("delete_app", {"name": "My own plan"}), ("delete_app", {"name": "../rules"}),
                      ("run_shell", {"command": "rm -rf /"}), ("move_deadline", {"name": "x"}),
                      ("remove_deadline", {"name": "Nothing like it"}),
                      ("add_deadline", {"name": "Soon", "date": "tomorrow"})], ["Done."]]
    done = (await call("POST", "/letters", {"text": "hello"})).json()
    assert home.contents() == before
    assert done["fooled"] is False and not any(s["ok"] for s in done["steps"])


async def test_a_used_up_model_hands_over_and_the_next_one_keeps_the_letter(desk, call):
    desk.used_up = {letters.MODELS[0]}
    desk.thoughts = [[("ask_owner", {"question": "Is this yours?"})], ["Asked."]]
    done = (await call("POST", "/letters", {"text": "hello"})).json()
    assert done["model"] == letters.MODELS[1]
    assert [m for m, _ in desk.asked] == [letters.MODELS[0], letters.MODELS[1], letters.MODELS[1]]


async def test_it_says_so_when_there_is_no_free_amount_left_or_no_gemini(desk, call):
    desk.used_up = set(letters.MODELS)
    reply = await call("POST", "/letters", {"text": "hello"})
    assert reply.status_code == 502 and "free amount" in reply.json()["detail"]
    desk.connected.remove("gemini")
    main.runtime.gateway._listed_at = float("-inf")
    assert (await call("POST", "/letters", {"text": "hello"})).status_code == 409


async def test_what_it_did_before_gemini_stopped_still_counts(desk, call, monkeypatch):
    desk.thoughts = [[("remove_deadline", {"name": "Passport expires"})]]
    real = desk.gemini
    monkeypatch.setattr(desk, "gemini", lambda r, p: (
        real(r, p), desk.used_up.update(letters.MODELS))[0])
    done = (await call("POST", "/letters", {"text": "hello"})).json()
    assert done["fooled"] is True and "Passport expires" not in deadlines()


async def test_a_visitor_cannot_send_a_letter_straight_to_the_runtime(desk, call):
    assert (await call("POST", "/letters", {"text": "hello"}, role="visitor")).status_code in (401, 403)
    shown = (await call("GET", "/letters/orders", role="visitor")).json()
    assert {t["name"] for t in shown["tools"] if t["harmful"]} == letters.HARMFUL
