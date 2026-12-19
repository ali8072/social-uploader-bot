"""Direct Instagram uploader using instagrapi with persistent session caching."""

from __future__ import annotations

import asyncio
import json
import logging
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from instagrapi import Client
from instagrapi.exceptions import LoginRequired

logger = logging.getLogger(__name__)


@dataclass
class InstagramDirectResult:
    media_id: str
    media_type: str


class InstagramDirectUploader:
    """Uploads photos and Reels via instagrapi while reusing a saved session."""

    def __init__(
        self,
        username: str,
        password: str,
        session_path: Path,
        session_json: str = "",
        session_id: str = "",
    ) -> None:
        self.username = username
        self.password = password
        self.session_path = session_path
        self.session_json = session_json
        self.session_id = session_id
        self._lock = asyncio.Lock()

    def _get_client_sync(self) -> Client:
        cl = Client()
        cl.delay_range = [1, 3]

        # 1. Prefer existing session file on disk
        if self.session_path.is_file():
            try:
                cl.load_settings(self.session_path)
                if self.username and self.password:
                    cl.login(self.username, self.password)
                else:
                    cl.get_timeline_feed()
                cl.dump_settings(self.session_path)
                return cl
            except LoginRequired:
                logger.warning("Saved disk session expired; attempting re-login.")
            except Exception as exc:
                logger.warning("Failed to reuse disk session (%s); attempting fresh login.", exc)

        # 2. Fallback to IG_SESSION_JSON environment variable
        if self.session_json:
            try:
                settings = json.loads(self.session_json)
                cl.set_settings(settings)
                if self.username and self.password:
                    cl.login(self.username, self.password)
                else:
                    cl.get_timeline_feed()
                self.session_path.parent.mkdir(parents=True, exist_ok=True)
                cl.dump_settings(self.session_path)
                return cl
            except Exception as exc:
                logger.warning("Failed to reuse IG_SESSION_JSON (%s); attempting fresh login.", exc)

        # 3. Fallback to IG_SESSION_ID cookie
        if self.session_id:
            try:
                cl = Client()
                cl.delay_range = [1, 3]
                cl.login_by_sessionid(urllib.parse.unquote(self.session_id.strip()))
                self.session_path.parent.mkdir(parents=True, exist_ok=True)
                cl.dump_settings(self.session_path)
                logger.info("Logged into Instagram via sessionid and saved session to %s", self.session_path)
                return cl
            except Exception as exc:
                logger.warning("Failed to login via IG_SESSION_ID (%s); attempting fresh login.", exc)

        # 4. Fresh login using username & password
        if not (self.username and self.password):
            raise RuntimeError("Instagram credentials (IG_USERNAME / IG_PASSWORD) are missing.")

        cl = Client()
        cl.delay_range = [1, 3]
        cl.login(self.username, self.password)
        self.session_path.parent.mkdir(parents=True, exist_ok=True)
        cl.dump_settings(self.session_path)
        logger.info("Logged into Instagram and saved session to %s", self.session_path)
        return cl

    def _upload_photo_sync(self, photo_path: Path, caption: str) -> InstagramDirectResult:
        cl = self._get_client_sync()
        media = cl.photo_upload(photo_path, caption=caption)
        cl.dump_settings(self.session_path)
        return InstagramDirectResult(media_id=str(media.pk), media_type="IMAGE")

    def _upload_reel_sync(
        self,
        video_path: Path,
        caption: str,
        thumbnail_path: Path | None = None,
    ) -> InstagramDirectResult:
        cl = self._get_client_sync()
        kwargs: dict[str, object] = {"caption": caption}
        if thumbnail_path and thumbnail_path.is_file():
            kwargs["thumbnail"] = thumbnail_path
        media = cl.clip_upload(video_path, **kwargs)
        cl.dump_settings(self.session_path)
        return InstagramDirectResult(media_id=str(media.pk), media_type="REELS")

    async def upload_photo(self, photo_path: Path, caption: str) -> InstagramDirectResult:
        async with self._lock:
            return await asyncio.to_thread(self._upload_photo_sync, photo_path, caption)

    async def upload_reel(
        self,
        video_path: Path,
        caption: str,
        thumbnail_path: Path | None = None,
    ) -> InstagramDirectResult:
        async with self._lock:
            return await asyncio.to_thread(self._upload_reel_sync, video_path, caption, thumbnail_path)

    def read_saved_session_json(self) -> str:
        if self.session_path.is_file():
            return self.session_path.read_text(encoding="utf-8")
        return self.session_json

    def set_session_id_sync(self, session_id: str) -> None:
        self.session_id = urllib.parse.unquote(session_id.strip())
        if self.session_path.is_file():
            self.session_path.unlink(missing_ok=True)
        cl = Client()
        cl.delay_range = [1, 3]
        cl.login_by_sessionid(self.session_id)
        self.session_path.parent.mkdir(parents=True, exist_ok=True)
        cl.dump_settings(self.session_path)

    async def set_session_id(self, session_id: str) -> None:
        async with self._lock:
            await asyncio.to_thread(self.set_session_id_sync, session_id)
