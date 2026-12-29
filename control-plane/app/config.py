from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    mode: str = Field("local", alias="SPRITEOS_MODE", pattern="^(local|sprite)$")
    sprite_name: str = Field("spriteos-personal", alias="SPRITE_NAME")
    runtime_url: str = Field("http://127.0.0.1:8080", alias="SPRITE_RUNTIME_URL")
    # Keys and the activity log. Outside the personal Sprite, so a rewind never touches them.
    data: Path = Field(ROOT / ".data", alias="CONTROL_DATA")
    static: Path = Field(ROOT / "static", alias="CONTROL_STATIC")

    sprites_api: str = Field("https://api.sprites.dev", alias="SPRITES_API_BASE")
    sprites_api_version: str = Field("2026-12-01", alias="SPRITES_API_VERSION")
    sprites_token: SecretStr = Field(SecretStr(""), alias="SPRITES_CONTROL_TOKEN")
    # What the owner types to sign in. `python -m app.owner` stores a hash instead of using this.
    # With neither, a deployed site is view-only for everyone.
    owner_key: SecretStr = Field(SecretStr(""), alias="OWNER_KEY")

    # Claude Code, signed in with the owner's own plan, writes the apps.
    builder_model: str = Field("opus", alias="BUILDER_MODEL")
    builder_effort: str = Field("medium", alias="BUILDER_EFFORT")

    # Local mode only: the runtime's home folder, copied to make save points.
    local_home: Path = Field(ROOT.parent / "sprite-runtime" / "home", alias="SPRITEOS_HOME")

    demo_rewind_after_s: float = Field(90, alias="DEMO_REWIND_AFTER_S")
    demo_gap_s: float = Field(20, alias="DEMO_GAP_S")
    demo_per_day: int = Field(60, alias="DEMO_PER_DAY")

    @property
    def is_sprite(self) -> bool:
        """Local mode trusts whoever opens the page, so a real token always rules it out."""
        return self.mode == "sprite" or bool(self.sprites_token.get_secret_value())
