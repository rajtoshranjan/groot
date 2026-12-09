"""Settings, read from GROOT_* environment variables and the repo's .env file."""

from datetime import time
from functools import cached_property
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})

Effort = Literal["low", "medium", "high", "xhigh", "max"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="GROOT_",
        env_file=REPO_ROOT / ".env",
        extra="ignore",
    )

    timezone: str

    host: str = "127.0.0.1"
    port: int = 8765
    # Client side only: where `groot ask` and the other client commands send
    # requests. Empty means this machine. Set it on the laptop once the service
    # runs on the always-on box, to its `tailscale serve` HTTPS address.
    service_url: str = ""

    llm_provider: str = "anthropic"
    anthropic_model: str = "claude-opus-5-5"
    openai_model: str = ""  # set when you run the Phase 1 comparison
    # Any OpenAI-compatible Chat Completions server, such as OCP on your Claude
    # subscription (docs/ocp.md). Plain http only to this machine.
    compat_base_url: str = "http://127.0.0.1:3456/v1"
    compat_model: str = "claude-opus-5-5"
    compat_api_key: SecretStr = SecretStr("")
    effort: Effort = "medium"
    max_tool_rounds: int = 8

    data_dir: Path = Path.home() / ".groot"
    servers_file: Path = REPO_ROOT / "config" / "servers.toml"

    # "fixture" serves config/fixtures/*.json so everything runs before Google is set up.
    google_source: Literal["google", "fixture"] = "fixture"
    fixtures_dir: Path = REPO_ROOT / "config" / "fixtures"
    mail_enabled: bool = True

    # Phase 5: holds on the assistant's own calendar. Needs the calendar.events
    # scope, so turning it on means signing in again.
    holds_enabled: bool = False
    holds_calendar_id: str = "primary"
    action_ttl_minutes: int = 30

    # Phase 4: timers, briefings and alerts. Turn on for the always-on box.
    scheduler_enabled: bool = False
    briefing_time: str = "07:30"  # local HH:MM; empty disables the briefing
    alert_interval_minutes: int = 10  # 0 disables mail alerts
    retention_days: int = 30  # mail-derived rows are deleted after this

    # Voice (Phase 3): `groot talk` hears you and answers aloud, all on this Mac.
    # Whisper runs locally (Apple Silicon); replies use the built-in `say`.
    voice_model: str = "mlx-community/whisper-large-v3-turbo"
    voice_language: str = ""  # empty detects it; "en" or "hi" to fix it
    voice_tts_voice: str = ""  # a `say -v` voice, e.g. "Lekha" for Hindi; empty: system voice
    voice_max_seconds: float = 15.0
    voice_silence_seconds: float = 1.2  # this much quiet after you speak ends the question

    # Where briefings and alerts go: one chat you own (docs/phase-4-always-on.md).
    notify_channel: Literal["none", "telegram", "discord"] = "none"
    telegram_bot_token: SecretStr = SecretStr("")
    telegram_chat_id: str = ""
    discord_webhook_url: SecretStr = SecretStr("")

    # The calendar to read: your own address once it is shared with the
    # assistant's account, or "primary" for the assistant account's own.
    google_calendar_id: str = "primary"
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    google_redirect_port: int = 8766

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown IANA time zone: {value!r}") from exc
        return value

    @field_validator("host")
    @classmethod
    def _loopback_only(cls, value: str) -> str:
        # The service must never be reachable from the network. Remote access
        # (Phase 4) goes through `tailscale serve`, which proxies to loopback.
        if value not in LOOPBACK_HOSTS:
            raise ValueError(f"host must be a loopback address, got {value!r}")
        return value

    @field_validator("compat_base_url")
    @classmethod
    def _https_or_loopback(cls, value: str) -> str:
        # Prompts carry calendar and mail: never in clear over a network.
        url = urlsplit(value)
        if url.scheme == "https" or (url.scheme == "http" and url.hostname in LOOPBACK_HOSTS):
            return value.rstrip("/")
        raise ValueError(f"compat_base_url must be https, or http to this machine; got {value!r}")

    @field_validator("service_url")
    @classmethod
    def _https_or_local(cls, value: str) -> str:
        # The bearer token travels with every request: never in clear over a network.
        if value and not value.startswith("https://"):
            raise ValueError(f"service_url must be an https:// address, got {value!r}")
        return value.rstrip("/")

    @field_validator("briefing_time")
    @classmethod
    def _clock_time(cls, value: str) -> str:
        if value:
            time.fromisoformat(value)
        return value

    @cached_property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "groot.db"

    @property
    def profile_path(self) -> Path:
        return self.data_dir / "profile.md"

    @property
    def api_token_path(self) -> Path:
        return self.data_dir / "api-token"

    @property
    def last_request_path(self) -> Path:
        return self.data_dir / "last-request"

    @property
    def google_token_path(self) -> Path:
        return self.data_dir / "google-token.json"

    @property
    def rulebook_path(self) -> Path:
        return self.data_dir / "rulebook.toml"

    @property
    def mail_labels_path(self) -> Path:
        return self.data_dir / "mail-labels.jsonl"

    @property
    def models_dir(self) -> Path:
        """Downloaded speech models, kept with the rest of your data."""
        return self.data_dir / "models"

    @property
    def base_url(self) -> str:
        return self.service_url or f"http://{self.host}:{self.port}"
