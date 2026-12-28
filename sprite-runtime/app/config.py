"""SpriteOS Runtime configuration — strictly zero provider secrets inside Sprite."""

from __future__ import annotations

import os
from pathlib import Path
from pydantic_settings import BaseSettings


class RuntimeSettings(BaseSettings):
    spriteos_mode: str = os.getenv("SPRITEOS_MODE", "local")
    sprite_name: str = os.getenv("SPRITE_NAME", "spriteos-personal")
    sprites_gateway_base: str = os.getenv(
        "SPRITES_GATEWAY_BASE", "https://api.sprites.dev/v1/gateway"
    )
    control_plane_url: str = os.getenv("CONTROL_PLANE_URL", "http://127.0.0.1:8090")
    allowed_origins: str = os.getenv("ALLOWED_ORIGINS", "*")

    box_connector_slug: str = os.getenv("BOX_CONNECTOR_SLUG", "box")
    box_upload_connector_slug: str = os.getenv("BOX_UPLOAD_CONNECTOR_SLUG", "box-upload")
    pinecone_connector_slug: str = os.getenv("PINECONE_CONNECTOR_SLUG", "pinecone")
    pinecone_api_version: str = os.getenv("PINECONE_API_VERSION", "2025-04")
    deepgram_connector_slug: str = os.getenv("DEEPGRAM_CONNECTOR_SLUG", "deepgram")
    workos_connector_slug: str = os.getenv("WORKOS_CONNECTOR_SLUG", "workos")
    workos_org_id: str = os.getenv("WORKOS_ORG_ID", "org_spriteos_personal")

    pinecone_index_host: str = os.getenv("PINECONE_INDEX_HOST", "")
    box_root_folder_id: str = os.getenv("BOX_ROOT_FOLDER_ID", "0")
    workos_client_id: str = os.getenv("WORKOS_CLIENT_ID", "client_spriteos_demo")

    runtime_root: Path = Path(__file__).resolve().parent.parent
    # Local-dev-only external mirror (strictly outside .local_checkpoints/)
    external_state_dir: Path = (
        Path(__file__).resolve().parent.parent.parent / ".local_external_state"
    )
    generated_apps_dir: Path = (
        Path(__file__).resolve().parent / "microapps" / "generated"
    )
    voice_chips_dir: Path = Path(__file__).resolve().parent.parent / "assets" / "voice_chips"

    @property
    def is_sprite_mode(self) -> bool:
        return self.spriteos_mode.lower() == "sprite"


settings = RuntimeSettings()
settings.external_state_dir.mkdir(parents=True, exist_ok=True)
settings.generated_apps_dir.mkdir(parents=True, exist_ok=True)
settings.voice_chips_dir.mkdir(parents=True, exist_ok=True)
