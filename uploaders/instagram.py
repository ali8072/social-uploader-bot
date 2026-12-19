"""Instagram Graph API uploader (supports Feed photos and Reels videos)."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)


@dataclass
class InstagramUploadResult:
    media_id: str
    media_type: str


class InstagramUploader:
    """Uploads photos and Reels to an Instagram Business/Creator account via Graph API."""

    def __init__(self, access_token: str, ig_user_id: str, api_version: str = "v21.0") -> None:
        self.access_token = access_token
        self.ig_user_id = ig_user_id
        self.base_url = f"https://graph.facebook.com/{api_version}"

    async def upload_photo(self, image_url: str, caption: str) -> InstagramUploadResult:
        """Create and publish an Instagram photo post."""
        async with httpx.AsyncClient(timeout=60.0) as client:
            creation_id = await self._create_container(
                client,
                {
                    "image_url": image_url,
                    "caption": caption,
                },
            )
            await self._wait_until_ready(client, creation_id, max_attempts=15, delay=2.0)
            media_id = await self._publish_container(client, creation_id)
            return InstagramUploadResult(media_id=media_id, media_type="IMAGE")

    async def upload_reel(
        self,
        video_url: str,
        caption: str,
        cover_url: str | None = None,
    ) -> InstagramUploadResult:
        """Create and publish an Instagram Reel."""
        payload = {
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "share_to_feed": "true",
        }
        if cover_url:
            payload["cover_url"] = cover_url

        async with httpx.AsyncClient(timeout=120.0) as client:
            creation_id = await self._create_container(client, payload)
            await self._wait_until_ready(client, creation_id, max_attempts=45, delay=4.0)
            media_id = await self._publish_container(client, creation_id)
            return InstagramUploadResult(media_id=media_id, media_type="REELS")

    async def _create_container(self, client: httpx.AsyncClient, payload: dict[str, str]) -> str:
        url = f"{self.base_url}/{self.ig_user_id}/media"
        data = {**payload, "access_token": self.access_token}
        resp = await client.post(url, data=data)
        body = resp.json()
        if resp.is_error or "id" not in body:
            raise RuntimeError(f"Instagram container creation failed: {body}")
        return str(body["id"])

    async def _wait_until_ready(
        self,
        client: httpx.AsyncClient,
        creation_id: str,
        max_attempts: int,
        delay: float,
    ) -> None:
        url = f"{self.base_url}/{creation_id}"
        params = {"fields": "status_code,status", "access_token": self.access_token}

        for attempt in range(max_attempts):
            resp = await client.get(url, params=params)
            body = resp.json()
            if resp.is_error:
                raise RuntimeError(f"Instagram status check failed: {body}")

            status_code = body.get("status_code")
            logger.debug("IG container %s status (%d/%d): %s", creation_id, attempt + 1, max_attempts, body)

            if status_code == "FINISHED":
                return
            if status_code in {"ERROR", "EXPIRED"}:
                raise RuntimeError(f"Instagram media processing failed: {body}")

            await asyncio.sleep(delay)

        raise TimeoutError("Timed out waiting for Instagram media container to finish processing.")

    async def _publish_container(self, client: httpx.AsyncClient, creation_id: str) -> str:
        url = f"{self.base_url}/{self.ig_user_id}/media_publish"
        data = {"creation_id": creation_id, "access_token": self.access_token}
        resp = await client.post(url, data=data)
        body = resp.json()
        if resp.is_error or "id" not in body:
            raise RuntimeError(f"Instagram publish failed: {body}")
        return str(body["id"])
