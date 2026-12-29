# SpriteOS

**Your self-growing personal micro-app operating system living on a single persistent Fly.io Sprite — zero secrets inside the VM, real Fly.io whole-OS checkpoint rewind, and zero data loss.**

> **Live Zero-Setup Demo (Dual-Sprite Production):** [https://spriteos-control-cap6l.sprites.app](https://spriteos-control-cap6l.sprites.app)  
> **Live Personal OS Sprite Runtime (`0` Secrets in Env):** [https://spriteos-personal-cap6l.sprites.app/health](https://spriteos-personal-cap6l.sprites.app/health)  
> Built for **Fly.io Hack-mas 2026** on **Fly.io Sprites** with **Zero-Secret Sprites Connectors** for **Box**, **Pinecone**, **Deepgram**, and **WorkOS**.

---

## 30-Second Judge Path (Zero Signup · Zero API Keys)

1. **Add or Audit a Real Box Document (`Vault Brief`):** Click **Run Box + Pinecone Audit** or add your own custom receipt/note directly into the durable Box vault and watch the live `Box+Pinecone` SHA-256 checksum update.
2. **Detonate a Live Rogue Update (`Run Rogue Update`):** Executes an isolated adversarial subprocess inside the Sprite that scans `os.environ`, `/proc/self/environ`, and credential paths — proving **0 API keys exist inside the Sprite VM** — while genuinely corrupting `Vault Brief` (`HTTP 500`).
3. **Rewind the Entire Linux OS (`Rewind Whole OS (~300ms)` or Voice `"Undo!"`):** Triggers a real out-of-band Fly.io Sprite Checkpoint Restore (`POST /v1/sprites/{name}/restore`) with a live millisecond stopwatch. `Vault Brief` snaps back healthy (`HTTP 200`) while your newly added **Box** file and **Pinecone** memories survive **100% intact**.
4. **Verify Scoped Sharing (`WorkOS Guest Share`):** Mint a single-app read-only WorkOS guest token (`vault-brief:read`) and click **Verify Live WorkOS Enforcement** to observe `HTTP 200` on `vault-brief` and `HTTP 403` blocked on `app-forge`.
5. **Grow Your OS (`App Forge` & `Voice Studio`):** Click any 1-click `.wav` voice command chip (no microphone required) or type a prompt in **App Forge** to auto-checkpoint the Sprite, generate a live executable Python micro-app on disk, inspect its Python source, and run it right from your Dock.

---

## Why Fly.io Sprites Is Structurally Irreplaceable Here

| Primitive | How SpriteOS Uses It |
| :--- | :--- |
| **Persistent Sleep-to-Zero Linux VM** | Hosts your personal OS, native audio processing, and dynamically forged Python micro-apps on persistent disk waking instantly on HTTP. |
| **~300ms Copy-on-Write Whole-VM Restore** | Snapshots the mutable OS layer before every app mutation; heals rogue updates or broken self-modifications in milliseconds. |
| **Zero-Secret Sprites Connectors Gateway** | All outbound calls to **Box**, **Pinecone**, **Deepgram**, and **WorkOS** route through `https://api.sprites.dev/v1/gateway/<provider>` with **no `Authorization` header** inside the Sprite. |
| **State-vs-Code Isolation** | Durable user files (**Box**) and cross-app semantic memory (**Pinecone**) live outside the Sprite filesystem overlay so whole-VM rollbacks never erase user data. |
| **Out-of-Band Control Plane** | `SPRITES_CONTROL_TOKEN` lives strictly inside `control-plane/` outside the Sprite VM; even root RCE inside the Sprite cannot steal keys or tamper with checkpoints. |

---

## Partner Integrations (All Load-Bearing)

- **Box (`box` connector):** Durable personal vault holding receipts, contracts, user-added notes, and generated clean Markdown audit reports outside the Sprite rollback boundary.
- **Pinecone (`pinecone` connector):** Shared cross-app personal semantic memory uniting `Vault Brief`, `Voice Studio`, and newly forged micro-apps.
- **Deepgram (`deepgram` connector):** Nova-3 speech transcription powering `Voice Studio` (4 instant 1-click `.wav` voice command chips including voice-triggered `"Undo!"` OS restore, plus live audio upload).
- **WorkOS (`workos` connector):** Scoped single-app guest sharing (`vault-brief:read` isolated from the rest of the OS) plus an immutable Audit Trail of every analysis, forge, chaos event, and share.

---

## Independent 1-Command Verification

```bash
# Start all 3 services locally (Windows PowerShell)
.\scripts\start_local.ps1

# Run the 12-check independent judge verifier
python scripts/judge_verify.py
```

The verifier independently confirms:
- `0` forbidden secrets in the Sprite runtime environment
- Control-plane token AND WorkOS guest-token signing key isolated strictly outside the Sprite VM
- Real Box custom-doc persistence + idempotent audit + Pinecone semantic search + real spoken English WAV Deepgram transcription + live domain-aware Python micro-app forging
- Live Rogue Update subprocess harvesting `0` secrets, triggering a real `HTTP 500` crash, and caught by live Checkpoint Diff
- Real Checkpoint restore returning `HTTP 200` with identical external Box+Pinecone SHA-256 checksum and custom user document preserved
- Read-only forensic shell allowlist blocking command injection (`HTTP 400`)
- Live WorkOS guest scope enforcement (`200` granted on `vault-brief`, `403` denied on `app-forge`)

## Architecture & Security

- `sprite-runtime/` — FastAPI persistent personal OS runtime (`:8080`, zero API keys inside VM).
- `control-plane/` — Isolated Fly.io Sprites checkpoint/restore orchestrator (`:8090`, Fly Machine deployable via `control-plane/fly.toml`).
- `web/` — Zero-friction Personal OS Desktop HUD (React 19 + TypeScript + Tailwind v4, Vercel-ready via `web/vercel.json`).
- See [docs/SECURITY.md](docs/SECURITY.md) for the trust boundary specification.
