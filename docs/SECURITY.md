# SpriteOS Security Model

1. **Zero Secrets Inside the Sprite VM:** Raw provider credentials for Box, Pinecone, Deepgram, and WorkOS never enter the Sprite's environment variables or filesystem. All external API calls route through the Fly.io Sprites Connectors Gateway (`https://api.sprites.dev/v1/gateway/<provider>/<path>`) with no `Authorization` header sent by Sprite code.
2. **Control-Plane Isolation:** `SPRITES_CONTROL_TOKEN` (used to create and restore ~300ms whole-VM checkpoints) lives exclusively in `control-plane/` outside the Sprite VM.
3. **State-vs-Code Separation:** Durable user files (Box) and semantic memories (Pinecone) live outside the Sprite's local filesystem overlay, so whole-VM checkpoint restores reverse broken code or rogue updates without erasing user data.
4. **Scoped Guest Sharing:** WorkOS enforces per-micro-app scoped read-only guest access and records an audit trail of every external mutation and share event.
