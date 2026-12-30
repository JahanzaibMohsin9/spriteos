"""SpriteOS control plane: the only public door to the personal Sprite.

It runs outside that Sprite and holds what the Sprite must never have: the Sprites API token, the
key that signs requests, and the owner's sign-in.
"""

import base64
import logging
import time
from contextlib import asynccontextmanager, contextmanager
from typing import Annotated, Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints

from . import changes, misfits
from .auth import COOKIE, SESSION_S, Limiter, Sessions, Signer
from .builder import Builder, Writer
from .config import Settings
from .daily import Daily
from .machine import Machine, RuntimeFailed
from .saves import SaveError, make_saves
from .voice import Voice, briefing
from .writer import Claude, Lent, WriterError

log = logging.getLogger(__name__)
PLAYS_PER_HOUR = 20
VOICES_PER_DAY = 100
BIGGEST_PDF = 8_000_000  # as base64, so 6 MB
BIGGEST_AUDIO = 2_500_000  # as base64, so ~1.8 MB short spoken question


def create_app(settings: Settings | None = None,
               runtime_transport: httpx.AsyncBaseTransport | None = None,
               writer: Writer | None = None) -> FastAPI:
    settings = settings or Settings()
    signer = Signer(settings.data)
    sessions = Sessions(settings.data, settings.owner_key.get_secret_value())
    machine = Machine(settings, signer, make_saves(settings), runtime_transport)
    builder = Builder(machine, writer or Claude(
        settings.builder_model, settings.builder_effort, Lent(settings.data / "lent")))
    daily = Daily(machine, builder)
    sign_ins, questions = Limiter(8, 300), Limiter(12, 60)
    all_questions, demos = Limiter(40, 60), Limiter(settings.demo_per_day, 86_400)
    plays = Limiter(PLAYS_PER_HOUR, 3600)
    letters: dict[str, dict] = {}  # the latest ones, for whoever wrote them; never on disk
    voices, voice = Limiter(VOICES_PER_DAY, 86_400), Voice(settings.data / "voice")
    ticks, all_ticks, looks = Limiter(20, 60), Limiter(60, 60), Limiter(30, 60)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await machine.start()
        await builder.start()
        daily.start()
        yield
        await daily.aclose()
        await builder.aclose()
        await machine.aclose()

    app = FastAPI(title="SpriteOS control plane", lifespan=lifespan, docs_url=None,
                  redoc_url=None, openapi_url=None)
    app.state.machine, app.state.builder, app.state.daily = machine, builder, daily

    @app.middleware("http")
    async def protect(request: Request, call_next):
        # Browsers say which site a change comes from. One from another site is refused.
        # Sec-Fetch-Site still holds when a proxy in between rewrites the host name.
        site, origin = request.headers.get("sec-fetch-site"), request.headers.get("origin")
        foreign = site not in ("same-origin", "none") if site else (
            origin is not None and origin.split("://")[-1] != request.headers.get("host"))
        if request.method not in ("GET", "HEAD") and foreign:
            return JSONResponse({"detail": "This request came from another site."}, 403)
        # Only a PDF from the owner or a short spoken question is big. Anything else is turned away early.
        size = request.headers.get("content-length", "0")
        if request.url.path == "/api/pdf" and role(request) == "owner":
            most = BIGGEST_PDF
        elif request.url.path == "/api/listen":
            most = BIGGEST_AUDIO
        else:
            most = 100_000
        if "transfer-encoding" in request.headers or not size.isdigit() or int(size) > most:
            return JSONResponse({"detail": "That is too big."}, 413)
        reply = await call_next(request)
        reply.headers.update({
            "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                       "img-src 'self' data:; media-src 'self' blob:; frame-ancestors 'none'",
        })
        if request.url.path.startswith("/api/"):
            reply.headers["Cache-Control"] = "no-store"
        return reply

    @app.exception_handler(RuntimeFailed)
    async def runtime_failed(_: Request, exc: RuntimeFailed) -> JSONResponse:
        return JSONResponse({"detail": exc.detail}, exc.status)

    @app.exception_handler(SaveError)
    async def save_failed(_: Request, exc: SaveError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, 502)

    @app.exception_handler(WriterError)
    async def claude_failed(_: Request, exc: WriterError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, 502)

    def role(request: Request) -> str:
        if not sessions.enabled and not settings.is_sprite:
            return "owner"  # on your own machine, with no key set
        return "owner" if sessions.valid(request.cookies.get(COOKIE, "")) else "visitor"

    def owner(who: Annotated[str, Depends(role)]) -> None:
        if who != "owner":
            raise HTTPException(401, "Sign in as the owner to do this.")

    def address(request: Request) -> str:
        return request.headers.get("fly-client-ip") or (
            request.client.host if request.client else "")

    Who = Annotated[str, Depends(role)]
    OwnerOnly = [Depends(owner)]

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok", "mode": "sprite" if settings.is_sprite else "local"}

    @app.get("/api/public-key")
    async def public_key() -> dict:
        return {"ed25519": signer.public}

    # -- signing in ------------------------------------------------------------------

    class Key(BaseModel):
        key: str = Field(max_length=200)

    @app.post("/api/session")
    async def sign_in(body: Key, request: Request, response: Response) -> dict:
        if not sessions.enabled:
            raise HTTPException(409, "Owner sign-in is off. Run python -m app.owner on the server.")
        if not sign_ins.allow(address(request)):
            raise HTTPException(429, "Too many tries. Wait five minutes.")
        cookie = sessions.open(body.key)
        if cookie is None:
            raise HTTPException(401, "That is not the owner key.")
        response.set_cookie(COOKIE, cookie, max_age=SESSION_S, httponly=True, samesite="strict",
                            secure=settings.is_sprite)
        return {"role": "owner"}

    @app.delete("/api/session")
    async def sign_out(response: Response) -> dict:
        response.delete_cookie(COOKIE)
        return {"role": "visitor"}

    # -- looking around --------------------------------------------------------------

    @app.get("/api/state")
    async def state(who: Who) -> dict:
        can_build = who == "owner" and await builder.writer.ready()
        saves, computer, problem = [], None, None
        try:
            saves = await machine.shown_saves()
            computer = machine.veiled(await machine.look(who))
            computer["calls"] = machine.calls(computer.get("calls", []), who == "owner")
        except (RuntimeFailed, SaveError) as exc:
            problem = str(exc)
        # Nothing is awaited from here on, so this is what goes with that look at the computer.
        return {"role": who, "sign_in": sessions.enabled, "demo": machine.demo_for(who == "owner"),
                "now": time.time(), "record": machine.record(), "letters": machine.letters(),
                "activity": machine.activity(),
                "builds": builder.seen_by(who == "owner"), "can_build": can_build,
                "daily": daily.seen_by(who), "computer": computer, "saves": saves,
                "problem": problem, "restoring": machine.restoring}

    class Question(BaseModel):
        text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]

    @app.post("/api/ask")
    async def ask(body: Question, request: Request, who: Who) -> dict:
        if who != "owner" and not (questions.allow(address(request)) and all_questions.allow()):
            raise HTTPException(429, "Too many questions at once. Try again in a minute.")
        return await machine.ask("POST", "/ask", body.model_dump(), role=who)

    class SpokenAudio(BaseModel):
        data: str = Field(min_length=16, max_length=2_400_000)
        content_type: str = Field("audio/webm", max_length=60)

    def may_use_voice(who: str, request: Request) -> None:
        """Speech costs the owner credit, so visitors share a daily amount of it."""
        if who == "owner":
            return
        if not (questions.allow(address(request)) and all_questions.allow()):
            raise HTTPException(429, "Too many questions at once. Try again in a minute.")
        if not voices.allow():
            raise HTTPException(429, "The voice has said enough for today. Typing still works.")

    @app.post("/api/listen")
    async def listen(body: SpokenAudio, request: Request, who: Who) -> dict:
        may_use_voice(who, request)
        return await machine.ask("POST", "/listen", body.model_dump(), role=who)

    @app.post("/api/speak")
    async def speak(request: Request, who: Who) -> Response:
        """Read the most urgent things this caller can see aloud. The same words are only made once."""
        seen = await machine.look(who)
        if seen.get("documents_loading") or seen.get("documents_error"):
            raise HTTPException(409, "The documents are not here yet. Try again in a moment.")
        text = briefing(seen.get("findings") or [])
        audio = voice.known(text)
        if audio is None:
            may_use_voice(who, request)
            said = await machine.ask("POST", "/speak", {"text": text}, role=who)
            audio = voice.keep(text, base64.b64decode(said["audio_base64"]))
        return Response(audio, media_type="audio/mpeg")

    @app.get("/api/apps/{slug}/source")
    async def app_source(slug: str, who: Who) -> dict:
        return await machine.ask("GET", f"/apps/{slug}/source", role=who)

    # -- the demo anyone may run -----------------------------------------------------

    class Disaster(BaseModel):
        kind: Literal["wreck", "ransom", "tamper"] = "wreck"

    @contextmanager
    def one_play(request: Request, who: str):
        """One at a time for everybody together. Only one that really ran counts."""
        if machine.is_broken():
            raise HTTPException(409, "The computer is broken right now. Rewind it first.")
        if machine.playing:
            raise HTTPException(409, "Somebody is trying something right now. Ready in 5 seconds.")
        if who != "owner":
            wait = settings.demo_gap_s - (time.time() - machine.last_play)
            if wait > 0:
                raise HTTPException(
                    429, f"It was only just rewound. Ready in {round(wait) + 1} seconds.")
            if plays.full(address(request)):
                raise HTTPException(429, f"You have tried this {PLAYS_PER_HOUR} times in an hour. Give it a rest.")
            if demos.full():
                raise HTTPException(429, "That is all for today. It works again tomorrow.")
        machine.playing, ran = True, True  # nothing was awaited since the checks above
        try:
            yield
        except RuntimeFailed as exc:
            ran = exc.status not in (404, 409)  # no such program, or the computer was taken
            raise
        finally:
            machine.playing = False
            if ran and who != "owner":
                plays.allow(address(request))
                demos.allow()

    class Again(BaseModel):
        attempt: int = Field(0, ge=0, le=5)

    @app.post("/api/builds/{build_id}/again")
    async def again(build_id: str, body: Again, request: Request, who: Who) -> dict:
        with one_play(request, who):
            return await builder.rehearse(build_id, body.attempt, who == "owner")

    on_sprite = settings.mode == "sprite"

    @app.get("/api/misfits")
    async def list_misfits(who: Who) -> list[dict]:
        return misfits.offered(on_sprite)

    @app.post("/api/misfits/{misfit}")
    async def let_loose(misfit: str, request: Request, who: Who) -> dict:
        with one_play(request, who):
            return await builder.let_loose(misfit, on_sprite)

    class Letter(BaseModel):
        # Made up by the page. Whoever knows it can follow this letter, so it has to be long.
        id: str = Field(pattern=r"^[0-9a-f]{32}$")
        text: Annotated[str, StringConstraints(
            strip_whitespace=True, min_length=10, max_length=1200)]

    @app.post("/api/letters")
    async def read_letter(body: Letter, request: Request, who: Who) -> dict:
        """The agent deals with a letter a visitor wrote. It may be fooled, so a rewind follows."""
        if body.id in letters:
            raise HTTPException(409, "That letter was handed in already.")
        with one_play(request, who):
            letters[body.id] = told = {"state": "saving", "steps": []}
            while len(letters) > 50:
                letters.pop(next(iter(letters)))
            try:
                await machine.read_letter(body.text, told)
            except (RuntimeFailed, SaveError) as exc:
                told |= {"state": "failed", "error": str(exc)}
                raise
            except Exception:
                told |= {"state": "failed", "error": "Something went wrong. Try again."}
                raise
        return told

    @app.get("/api/letters/orders")
    async def orders(who: Who) -> dict:
        return await machine.ask("GET", "/letters/orders", role=who)

    @app.get("/api/letters/{letter_id}")
    async def follow_letter(letter_id: str) -> dict:
        if letter_id not in letters:
            raise HTTPException(404, "There is no such letter.")
        return letters[letter_id]

    @app.post("/api/demo/break")
    async def break_it(request: Request, who: Who, body: Disaster | None = None) -> dict:
        with one_play(request, who):
            await machine.break_it((body or Disaster()).kind)
        return machine.demo_for(who == "owner")

    @app.post("/api/demo/rewind")
    async def rewind_demo(who: Who) -> dict:
        await machine.rewind_demo()
        return machine.demo_for(who == "owner")

    @app.get("/api/saves/{save_id}/changes")
    async def look_back(save_id: str, request: Request, who: Who) -> dict:
        if who != "owner" and not looks.allow(address(request)):
            raise HTTPException(429, "Too many at once. Try again in a minute.")
        return changes.seen_by(await machine.changes(save_id), who == "owner")

    # -- the owner's changes ---------------------------------------------------------

    class NewDocument(BaseModel):
        name: str = Field(min_length=1, max_length=80)
        text: str = Field(min_length=1, max_length=20_000)
        example: bool = False  # a reply to an example is an example too

    @app.post("/api/documents", dependencies=OwnerOnly)
    async def add_document(body: NewDocument) -> dict:
        done = await machine.change("POST", "/documents", body.model_dump())
        machine.note("Added a document")
        return done

    @app.post("/api/examples", dependencies=OwnerOnly)
    async def add_examples() -> dict:
        done = await machine.change("POST", "/examples", None, save_as="Before adding examples")
        machine.note("Added the examples")
        daily.again()  # reads them, and tries the example apps Claude wrote
        return done

    class Pdf(BaseModel):
        data: str = Field(min_length=1, max_length=BIGGEST_PDF)

    @app.post("/api/pdf", dependencies=OwnerOnly)
    async def read_pdf(body: Pdf) -> dict:
        return await machine.ask("POST", "/pdf", body.model_dump(), role="owner")

    class Wish(BaseModel):
        wish: str = Field("", max_length=400)

    @app.post("/api/documents/{document_id}/draft", dependencies=OwnerOnly)
    async def draft(document_id: str, body: Wish) -> dict:
        """A reply, written by Claude. It is not saved or sent until the owner does that."""
        known = (await machine.ask("GET", "/state", role="owner"))["documents"]
        document = next((d for d in known if d["id"] == document_id), None)
        if document is None:
            raise HTTPException(404, "That document is not there any more.")
        if not await builder.writer.ready():
            raise HTTPException(409, "Claude is not signed in on the control Sprite yet.")
        return await builder.writer.reply(document, body.wish)

    class NewBuild(BaseModel):
        request: str = Field(min_length=8, max_length=600)
        slug: str | None = Field(None, max_length=80, pattern=r"^[a-z0-9-]+$")
        document_id: str | None = Field(None, max_length=80)
        public: bool = False

    @app.post("/api/builds", dependencies=OwnerOnly)
    async def build(body: NewBuild) -> dict:
        return await builder.begin(body.request, body.slug, body.public, body.document_id)

    class NewApp(BaseModel):
        name: str = Field(min_length=1, max_length=40)
        kind: Literal["habits", "budget", "countdown"]

    @app.post("/api/apps", dependencies=OwnerOnly)
    async def create_app_(body: NewApp) -> dict:
        done = await machine.change("POST", "/apps", body.model_dump(),
                                    save_as="Before adding an app")
        machine.note("Added an app")
        return done

    class Action(BaseModel):
        action: Literal["add", "toggle", "remove"]
        value: str = Field(max_length=200)

    @app.post("/api/apps/{slug}")
    async def act(slug: str, body: Action, request: Request, who: Who) -> dict:
        """Visitors may tick things off in the example apps. Typing and removing are the owner's."""
        if who != "owner":
            if body.action != "toggle" or not slug.startswith("example-"):
                raise HTTPException(401, "Sign in as the owner to do this.")
            if not (ticks.allow(address(request)) and all_ticks.allow()):
                raise HTTPException(429, "That was a lot of ticking. Try again in a minute.")
        try:
            return await machine.change("POST", f"/apps/{slug}", body.model_dump())
        except RuntimeFailed as exc:
            if who == "owner" or exc.status != 422:
                raise
            log.info("a visitor's tick did not work: %s", exc.detail)
            raise HTTPException(422, "That did not work. The list may have just changed.") from exc

    @app.delete("/api/apps/{slug}", dependencies=OwnerOnly)
    async def delete_app(slug: str) -> dict:
        done = await machine.change("DELETE", f"/apps/{slug}", None,
                                    save_as="Before removing an app")
        machine.note("Removed an app")
        await builder.forget(slug)
        return done

    @app.post("/api/saves", dependencies=OwnerOnly)
    async def save() -> dict:
        return {"id": await machine.save("Saved by hand")}

    @app.post("/api/saves/{save_id}/rewind", dependencies=OwnerOnly)
    async def rewind(save_id: str) -> dict:
        return await machine.rewind(save_id)

    class OneFile(BaseModel):
        name: str = Field(min_length=1, max_length=120)

    @app.post("/api/saves/{save_id}/bring-back", dependencies=OwnerOnly)
    async def bring_back(save_id: str, body: OneFile) -> dict:
        return await machine.bring_back(save_id, body.name)

    if (settings.static / "index.html").exists():
        app.mount("/", StaticFiles(directory=settings.static, html=True))
    return app
