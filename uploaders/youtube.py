"""YouTube Data API v3 uploader."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

logger = logging.getLogger(__name__)

YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
TOKEN_URI = "https://oauth2.googleapis.com/token"


@dataclass
class YouTubeUploadResult:
    video_id: str
    url: str
    thumbnail_warning: str | None = None


class YouTubeUploader:
    """Uploads videos/Shorts to YouTube using OAuth2 refresh token."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        default_privacy: str = "public",
    ) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.refresh_token = refresh_token
        self.default_privacy = default_privacy

    def _build_service(self):
        creds = Credentials(
            token=None,
            refresh_token=self.refresh_token,
            token_uri=TOKEN_URI,
            client_id=self.client_id,
            client_secret=self.client_secret,
            scopes=[YOUTUBE_UPLOAD_SCOPE],
        )
        return build("youtube", "v3", credentials=creds, cache_discovery=False)

    def _upload_sync(
        self,
        video_path: Path,
        title: str,
        description: str,
        privacy_status: str | None = None,
        tags: list[str] | None = None,
        thumbnail_path: Path | None = None,
    ) -> YouTubeUploadResult:
        youtube = self._build_service()
        safe_title = (title.strip() or "New Video")[:100]
        privacy = privacy_status or self.default_privacy

        snippet: dict[str, object] = {
            "title": safe_title,
            "description": description.strip(),
            "categoryId": "22",  # People & Blogs
        }
        if tags:
            snippet["tags"] = tags

        body = {
            "snippet": snippet,
            "status": {
                "privacyStatus": privacy,
                "selfDeclaredMadeForKids": False,
            },
        }

        media = MediaFileUpload(
            str(video_path),
            chunksize=4 * 1024 * 1024,
            resumable=True,
        )
        request = youtube.videos().insert(
            part="snippet,status",
            body=body,
            media_body=media,
        )

        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                logger.info("YouTube upload progress: %.1f%%", status.progress() * 100)

        video_id = str(response["id"])
        thumb_warning: str | None = None
        if thumbnail_path and thumbnail_path.is_file():
            try:
                youtube.thumbnails().set(
                    videoId=video_id,
                    media_body=MediaFileUpload(str(thumbnail_path)),
                ).execute()
            except Exception as exc:
                logger.warning("YouTube thumbnail upload failed for %s: %s", video_id, exc)
                thumb_warning = f"ویدیو آپلود شد ولی کاور ست نشد ({exc})"

        return YouTubeUploadResult(
            video_id=video_id,
            url=f"https://youtu.be/{video_id}",
            thumbnail_warning=thumb_warning,
        )

    async def upload_video(
        self,
        video_path: Path,
        title: str,
        description: str,
        privacy_status: str | None = None,
        tags: list[str] | None = None,
        thumbnail_path: Path | None = None,
    ) -> YouTubeUploadResult:
        """Upload a video asynchronously in a worker thread."""
        return await asyncio.to_thread(
            self._upload_sync,
            video_path,
            title,
            description,
            privacy_status,
            tags,
            thumbnail_path,
        )
