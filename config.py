"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

load_dotenv()


def _parse_allowed_users(raw: str) -> set[int]:
    users: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            users.add(int(part))
    return users


def _resolve_public_base_url() -> str:
    explicit = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if explicit:
        return explicit
    railway_domain = os.getenv("RAILWAY_PUBLIC_DOMAIN", "").strip().rstrip("/")
    if railway_domain:
        if railway_domain.startswith("http"):
            return railway_domain
        return f"https://{railway_domain}"
    return ""


@dataclass(frozen=True)
class Config:
    telegram_bot_token: str
    allowed_user_ids: set[int]
    public_base_url: str
    port: int
    media_dir: Path

    ig_access_token: str
    ig_user_id: str
    ig_graph_api_version: str

    ig_username: str
    ig_password: str
    ig_session_json: str
    ig_session_id: str
    ig_session_path: Path

    youtube_client_id: str
    youtube_client_secret: str
    youtube_refresh_token: str
    youtube_default_privacy: str

    @property
    def instagram_mode(self) -> Literal["graph", "direct", "none"]:
        if self.ig_access_token and self.ig_user_id and self.public_base_url:
            return "graph"
        if (self.ig_username and self.ig_password) or self.ig_session_json or self.ig_session_id:
            return "direct"
        return "none"

    @property
    def instagram_enabled(self) -> bool:
        return self.instagram_mode != "none"

    @property
    def youtube_enabled(self) -> bool:
        return bool(
            self.youtube_client_id
            and self.youtube_client_secret
            and self.youtube_refresh_token
        )


def load_config() -> Config:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is required.")

    media_dir = Path(os.getenv("MEDIA_DIR", "/tmp/social_uploader_media"))
    media_dir.mkdir(parents=True, exist_ok=True)

    session_path = Path(os.getenv("IG_SESSION_PATH", str(media_dir / "ig_session.json")))

    privacy = os.getenv("YOUTUBE_DEFAULT_PRIVACY", "public").strip().lower()
    if privacy not in {"public", "unlisted", "private"}:
        privacy = "public"

    return Config(
        telegram_bot_token=token,
        allowed_user_ids=_parse_allowed_users(os.getenv("ALLOWED_USER_IDS", "")),
        public_base_url=_resolve_public_base_url(),
        port=int(os.getenv("PORT", "8080")),
        media_dir=media_dir,
        ig_access_token=os.getenv("IG_ACCESS_TOKEN", "").strip(),
        ig_user_id=os.getenv("IG_USER_ID", "").strip(),
        ig_graph_api_version=os.getenv("IG_GRAPH_API_VERSION", "v21.0").strip(),
        ig_username=os.getenv("IG_USERNAME", "").strip(),
        ig_password=os.getenv("IG_PASSWORD", "").strip(),
        ig_session_json=os.getenv("IG_SESSION_JSON", "").strip(),
        ig_session_id=os.getenv("IG_SESSION_ID", "").strip(),
        ig_session_path=session_path,
        youtube_client_id=os.getenv("YOUTUBE_CLIENT_ID", "").strip(),
        youtube_client_secret=os.getenv("YOUTUBE_CLIENT_SECRET", "").strip(),
        youtube_refresh_token=os.getenv("YOUTUBE_REFRESH_TOKEN", "").strip(),
        youtube_default_privacy=privacy,
    )
