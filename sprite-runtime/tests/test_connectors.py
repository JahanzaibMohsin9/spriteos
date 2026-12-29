import httpx
import pytest

from app import main
from app.config import settings
from app.main import Runtime

from .fakes import Cloud


@pytest.fixture
def on_sprite(computer, monkeypatch):
    def make(cloud):
        monkeypatch.setattr(settings, "mode", "sprite")
        runtime = Runtime()
        runtime.gateway._http = httpx.AsyncClient(transport=cloud.transport())
        monkeypatch.setattr(main, "runtime", runtime)

        async def no_wait(_):
            pass
        monkeypatch.setattr("app.stores.asyncio.sleep", no_wait)
        return cloud
    return make


async def test_a_document_really_goes_to_box_and_pinecone(on_sprite, call):
    cloud = on_sprite(Cloud())
    saved = await call("POST", "/documents", {"name": "Rent", "text": "Landlord: Ann\nRent: $900"})
    assert saved.status_code == 200, saved.text
    stored = cloud.files[saved.json()["id"]]
    assert stored["data"] == b"Landlord: Ann\nRent: $900" and stored["name"] == "Rent.txt"
    assert cloud.folders[stored["parent"]] == ("Documents", next(
        i for i, f in cloud.folders.items() if f[0] == "SpriteOS"))
    assert list(cloud.vectors) == [f"box-{saved.json()['id']}"]
    found = (await call("POST", "/ask", {"text": "who is my landlord"})).json()
    assert found["matches"][0]["line"] == "Landlord: Ann" and found["searched_with"] == "pinecone"


async def test_searching_before_anything_is_remembered_finds_nothing(on_sprite, call):
    on_sprite(Cloud())
    reply = await call("POST", "/ask", {"text": "lease deadline"})
    assert reply.status_code == 200 and reply.json()["matches"] == []


async def test_a_question_about_something_else_finds_nothing(on_sprite, call):
    on_sprite(Cloud())
    await call("POST", "/examples")
    assert (await call("POST", "/ask", {"text": "banana pancake recipe"})).json()["matches"] == []
    found = (await call("POST", "/ask", {"text": "alpaca grinder cedar"})).json()["matches"]
    assert [m["document"] for m in found] == ["Holiday gifts receipt.txt"]


async def test_saving_the_same_name_replaces_it(on_sprite, call):
    cloud = on_sprite(Cloud())
    first = (await call("POST", "/documents", {"name": "Rent", "text": "one"})).json()
    second = (await call("POST", "/documents", {"name": "Rent", "text": "two"})).json()
    assert first["id"] == second["id"] and cloud.files[first["id"]]["data"] == b"two"
    state = (await call("GET", "/state")).json()
    assert [d["text"] for d in state["documents"]] == ["two"]


async def test_the_rest_of_the_box_account_is_never_read(on_sprite, call):
    on_sprite(Cloud())
    state = (await call("GET", "/state")).json()
    assert state["documents"] == [] and "private root file" not in str(state)


async def test_visitors_only_see_examples(on_sprite, call):
    on_sprite(Cloud())
    await call("POST", "/documents", {"name": "Diary", "text": "Lease secret deadline"})
    assert (await call("POST", "/examples")).status_code == 200
    seen = (await call("GET", "/state", role="visitor")).json()
    assert len(seen["documents"]) == 4 and all(d["example"] for d in seen["documents"])
    asked = await call("POST", "/ask", {"text": "lease secret deadline"}, role="visitor")
    assert asked.json()["matches"] and "Diary" not in asked.text
    assert len((await call("GET", "/state")).json()["documents"]) == 5


async def test_nothing_is_pretended_when_a_service_is_missing(on_sprite, call):
    on_sprite(Cloud(connected=["pinecone"]))
    saved = await call("POST", "/documents", {"name": "Rent", "text": "x"})
    assert saved.status_code == 409 and "box is not connected" in saved.json()["detail"]
    state = (await call("GET", "/state")).json()
    assert {s["id"]: s["state"] for s in state["services"]} == {
        "box": "missing", "pinecone": "connected"}
    assert state["documents"] == [] and "not connected" in state["documents_error"]
    assert [c for c in state["calls"] if c["service"] == "box"] == []


async def test_a_failing_service_is_reported_with_its_real_status(on_sprite, call):
    cloud = on_sprite(Cloud())
    cloud.fail["box"] = 503
    saved = await call("POST", "/documents", {"name": "Rent", "text": "x"})
    assert saved.status_code == 502 and "503" in saved.json()["detail"]
    calls = (await call("GET", "/state")).json()["calls"]
    assert calls and all(c["status"] == 503 for c in calls if c["service"] == "box")


async def test_local_mode_records_no_service_calls(call):
    await call("POST", "/examples")
    await call("POST", "/ask", {"text": "lease deadline"})
    state = (await call("GET", "/state")).json()
    assert state["calls"] == [] and {s["state"] for s in state["services"]} == {"local"}
