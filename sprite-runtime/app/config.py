"""Runtime settings. None of them is a secret, and none may ever become one."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    mode: str = Field("local", alias="SPRITEOS_MODE", pattern="^(local|sprite)$")
    sprite_name: str = Field("spriteos-personal", alias="SPRITE_NAME")
    control_plane_url: str = Field("http://127.0.0.1:8090", alias="CONTROL_PLANE_URL")

    # Everything the owner can change on this computer lives here, so a rewind visibly undoes it.
    home: Path = Field(ROOT / "home", alias="SPRITEOS_HOME")
    # Stands in for Box and Pinecone in local mode only.
    local_store: Path = Field(ROOT.parent / ".local_external_state", alias="SPRITEOS_LOCAL_STORE")

    box_folder: str = Field("SpriteOS", alias="BOX_FOLDER_NAME")
    pinecone_index: str = Field("spriteos-memory", alias="PINECONE_INDEX")

    @property
    def is_sprite(self) -> bool:
        return self.mode == "sprite"


settings = Settings()
