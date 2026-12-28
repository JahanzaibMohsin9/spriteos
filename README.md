# SpriteOS

**Your self-growing personal micro-app operating system living on a single persistent Fly.io Sprite — with zero secrets inside the VM and ~300ms whole-OS rollback.**

> Built for **Fly.io Hack-mas 2026** using **Fly.io Sprites**, **Sprites Connectors Gateway**, **Box**, **Pinecone**, **Deepgram**, and **WorkOS**.

## What SpriteOS Does

1. **Self-Growing Personal Cloud OS:** Runs on a persistent, sleep-to-zero Fly.io Sprite with pre-installed live personal micro-apps (`Vault Brief`, `Voice Studio`, `App Forge`) and builds new bespoke tools on demand via voice or text.
2. **Zero State-vs-Code Rollback Coupling:** Durable personal files (**Box**) and cross-app semantic memory (**Pinecone**) live outside the Sprite behind zero-secret Sprites Connectors — so rewinding the whole Linux VM in ~300ms reverses broken app mutations without losing a single document or memory.
3. **Live Zero-Secret & Chaos Proof:** Trigger a real rogue script inside the Sprite that probes `env`, `/proc`, and disk proving **0 API keys exist inside the VM**, intentionally breaks a live micro-app, and snaps the entire OS back to healthy state via a **~300ms Fly.io Sprite Checkpoint Restore**.
4. **Scoped Family/Guest Sharing:** Share a single personal micro-app via **WorkOS** scoped guest access with a full audit trail — without exposing the rest of your Sprite OS.

## Architecture

- `sprite-runtime/` — FastAPI persistent personal OS runtime living inside the Fly.io Sprite (`:8080`, zero API keys on disk/env).
- `control-plane/` — Out-of-band Fly.io Sprites lifecycle orchestrator (`:8090`, holds `SPRITES_CONTROL_TOKEN` strictly outside the Sprite for checkpoint create/restore).
- `web/` — Zero-friction Personal OS Desktop HUD (React + TypeScript + Tailwind).
- `scripts/judge_verify.py` — One-command independent health, zero-secret, and rollback verifier.

## Quick Start (Local)

```bash
cp .env.example .env

# 1. Sprite Runtime (:8080)
cd sprite-runtime && uv sync && uv run uvicorn app.main:app --port 8080 --reload

# 2. Control Plane (:8090)
cd control-plane && uv sync && uv run uvicorn app.main:app --port 8090 --reload

# 3. Desktop HUD (:5173)
cd web && npm install && npm run dev

# 4. Run 1-command verifier
python scripts/judge_verify.py
```

## Security Model

Inside the Fly.io Sprite, all partner integrations (**Box**, **Pinecone**, **Deepgram**, **WorkOS**) route through `https://api.sprites.dev/v1/gateway/<provider>/<path>` with **no `Authorization` header** — the Fly.io Sprites Gateway authenticates the Sprite and injects organization-level credentials outside the VM boundary. See `docs/SECURITY.md` for details.
