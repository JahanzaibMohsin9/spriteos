# SpriteOS

A personal computer you're allowed to break. It runs on one [Fly.io Sprite](https://sprites.dev), reads your paperwork, finds deadlines and price rises, and runs small apps. When something wrecks it, it rewinds.

**Try it: <https://spriteos-control-cap6l.sprites.app>** (no sign-up)

1. Look at what the example documents need from you, or search them.
2. Press **Break it**. A save point is made, then a rogue program really runs on the Sprite. It hunts for keys, overwrites the document review with broken code, and deletes every app.
3. Look around. The page shows the real errors.
4. Press **Rewind**. The Sprite is restored, every file is compared with the save point, and you see how long it took. If you walk away, it rewinds by itself.

Built for Fly.io Hack-mas 2026.

## What each part does

| Part | Where it runs | Job |
| :-- | :-- | :-- |
| `sprite-runtime/` | The personal Sprite | Documents, search, apps, and the rogue program |
| `control-plane/` | A second Sprite | The website's only door. Holds the Fly token, owner sign-in, save points and rewinds |
| `web/` | Built into the control plane | The interface (React) |

**Box** keeps the documents in a `SpriteOS` folder. **Pinecone** embeds them and searches by meaning. Both go through Sprites connectors, so the personal Sprite holds no key for either. Documents live outside the Sprite, so a rewind never loses one.

**Apps are real programs.** Each is one Python file with its data beside it, made from one of three templates: habits, budget or countdown. You can read an app's code in the page. A save point is made before an app is added or removed, and an app that fails to start is undone.

The **Connections** page lists requests that were really sent to Box and Pinecone, with the status that came back. If a service is not connected, the page says so. There is no sample data standing in for a missing service.

## Run it on your computer

You need [uv](https://docs.astral.sh/uv/) and Node 22 or newer.

```powershell
.\scripts\start_local.ps1
```

Then open <http://localhost:5173>. Local mode needs no accounts: documents are files, search matches words, and a save point is a copy of a folder. The page says when you are in local mode. The rogue program does not hunt for keys there, because that would be your own computer.

## Check it

```bash
cd sprite-runtime && uv run pytest     # apps, rogue program, Box and Pinecone against strict fakes
cd control-plane && uv run pytest      # sign-in, limits, save points, automatic rewind
python scripts/judge_verify.py         # breaks and rewinds a running copy, from the outside
python scripts/judge_verify.py https://spriteos-control-cap6l.sprites.app
```

## Deploy it

Connect Box and Pinecone to the personal Sprite in the Sprites dashboard, then run `bash scripts/deploy.sh`. Set your owner key at a private prompt:

```bash
flyctl sprites exec -s spriteos-control --tty -- bash /home/sprite/spriteos-cp/set-owner-key
```

Until you do, the site is view-only for everyone. See [docs/SECURITY.md](docs/SECURITY.md) for what is protected and what is not.
