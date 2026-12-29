# SpriteOS

A personal computer you're allowed to break. It runs on one [Fly.io Sprite](https://sprites.dev), reads your paperwork and finds deadlines and price rises. Describe an app and Claude writes it, runs it here for real, and rewinds the whole computer if it fails.

**Try it: <https://spriteos-control-cap6l.sprites.app>** (no sign-up)

1. Look at what the example documents need from you, or search them.
2. Press **Break it**. A save point is made, then a rogue program really runs on the Sprite. It hunts for keys, overwrites the document review with broken code, and deletes every app.
3. Look around. The page shows the real errors.
4. Press **Rewind**. The Sprite is restored, every file is compared with the save point, and you see how long it took. If you walk away, it rewinds by itself.

Built for Fly.io Hack-mas 2026.

## An app from a sentence

The owner types something like *"Split a dinner bill. I type 'Sam pasta 18.50' and it adds a 15% tip"*, or presses **Make an app from this** on a letter. Then:

1. Claude decides how to test the app, before any code exists.
2. Claude writes the program.
3. A save point is made. The program runs on the Sprite, against those tests and some odd input. It must also keep its data between runs and touch no file but its own.
4. If anything fails, the Sprite is restored to the save point. Claude gets the real error and tries again, three times at most.
5. What it learned from a failure goes into Pinecone and is looked up for the next build that resembles it.

Every step is recorded, failures too. **How it was built** on an app shows the record.

## What each part does

| Part | Where it runs | Job |
| :-- | :-- | :-- |
| `sprite-runtime/` | The personal Sprite | Documents, search, apps, and the rogue program |
| `control-plane/` | A second Sprite | The website's only door. Holds the Fly token, both sign-ins, save points, rewinds and the app builder |
| `web/` | Built into the control plane | The interface (React) |

**Box** keeps the documents in a `SpriteOS` folder. **Pinecone** embeds them, searches by meaning, and remembers what failed builds taught. Both go through Sprites connectors, so the personal Sprite holds no key for either. Documents live outside the Sprite, so a rewind never loses one.

**Apps are real programs.** Each is one Python file with its data beside it, written by Claude or made from a template. You can read an app's code in the page. On the Sprite each app runs locked in: no network, no view of other programs, and a disk it can only read, except for the apps folder.

The **Connections** page lists requests that were really sent to Box and Pinecone, with the status that came back. If a service is not connected, the page says so. There is no sample data standing in for a missing service.

## Run it on your computer

You need [uv](https://docs.astral.sh/uv/) and Node 22 or newer.

```powershell
.\scripts\start_local.ps1
```

Then open <http://localhost:5173>. Local mode needs no accounts: documents are files, search matches words, and a save point is a copy of a folder. If [Claude Code](https://code.claude.com) is installed and signed in, it builds apps here too. The page says when you are in local mode. The rogue program does not hunt for keys there, because that would be your own computer.

## Check it

```bash
cd sprite-runtime && uv run pytest     # apps, rogue program, Box and Pinecone against strict fakes
cd control-plane && uv run pytest      # sign-in, limits, save points, automatic rewind, app builder
python scripts/judge_verify.py         # breaks and rewinds a running copy, from the outside
python scripts/judge_verify.py https://spriteos-control-cap6l.sprites.app
```

`sprite-runtime/tests/lock_on_sprite.py` runs eight hostile apps against the lock on a real Sprite. One tries the connectors, one tries to rewrite the runtime, one never ends.

## Deploy it

Connect Box and Pinecone to the personal Sprite in the Sprites dashboard, then run `bash scripts/deploy.sh`. Set your owner key at a private prompt:

```bash
flyctl sprites exec -s spriteos-control --tty -- bash /home/sprite/spriteos-cp/set-owner-key
```

To build apps, sign Claude Code in on the control Sprite. It uses your Claude plan, and no API key is involved:

```bash
flyctl sprites exec -s spriteos-control --tty -- claude auth login
```

Until you set the owner key, the site is view-only for everyone. See [docs/SECURITY.md](docs/SECURITY.md) for what is protected and what is not.
