import re
from urllib.parse import urlparse

import httpx

from app.config import settings
from app.providers.base import Track

API = "https://api.uncommonear.com/v1"
TIMEOUT = 10
MAX_AUDIO_BYTES = 48 * 1024 * 1024
AUDIO_TYPES = {"audio/mpeg", "audio/mp3", "audio/flac", "audio/wav", "audio/x-wav", "audio/ogg", "audio/mp4", "application/octet-stream"}


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.uncommon_ear_api_key}"}


def _safe_url(value: str | None) -> bool:
    parsed = urlparse(value or "")
    return parsed.scheme == "https" and bool(parsed.netloc)


def _eligible(row: dict) -> bool:
    license_info = row.get("license") or {}
    terms = row.get("terms") or {}
    return (
        row.get("kind", "music") == "music"
        and license_info.get("id") == "cc0"
        and license_info.get("status") == "verified"
        and terms.get("commercial") is True
        and terms.get("share_alike") is False
        and _safe_url(row.get("original_url"))
    )


async def search(query: str) -> list[Track]:
    if not settings.uncommon_ear_api_key:
        return []
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True, headers=_headers()) as client:
        response = await client.get(
            f"{API}/search",
            params={
                "q": query,
                "kind": "music",
                "license": "cc0",
                "commercial": "true",
                "share_alike": "false",
                "curated": "true",
                "limit": 50,
                "sort": "relevance",
            },
        )
        response.raise_for_status()
        rows = response.json().get("tracks") or []

    tracks = []
    for row in rows:
        if not isinstance(row, dict) or not _eligible(row):
            continue
        track_id = str(row.get("id") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", track_id):
            continue
        title = str(row.get("title") or "").strip()
        if not title:
            continue
        duration = row.get("duration_s")
        original = str(row.get("original_url") or "")
        extension = urlparse(original).path.rsplit(".", 1)[-1].lower() if "." in urlparse(original).path else ""
        tracks.append(Track(
            title=title[:200],
            artist=str(row.get("artist") or "Unknown")[:180],
            duration_seconds=int(duration) if isinstance(duration, (int, float)) and duration > 0 else None,
            artwork_url=None,
            source="Uncommon Ear · CC0",
            source_url=row.get("page_url") if _safe_url(row.get("page_url")) else "https://uncommonear.com",
            downloadable=True,
            download_url=f"/api/download/uncommon-ear/{track_id}",
            lossless=extension in {"flac", "wav", "aiff"},
            provider_track_id=track_id,
        ))
    return tracks


async def resolve_download(track_id: str) -> str | None:
    if not settings.uncommon_ear_api_key or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", track_id or ""):
        return None
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True, headers=_headers()) as client:
        response = await client.get(f"{API}/tracks/{track_id}")
        if response.status_code != 200:
            return None
        row = response.json()
        if not isinstance(row, dict) or not _eligible(row):
            return None
        destination = row.get("original_url")
        if not _safe_url(destination):
            return None
        try:
            head = await client.head(destination)
        except httpx.HTTPError:
            return None
        if head.status_code >= 400:
            return None
        mime = head.headers.get("content-type", "").split(";", 1)[0].lower()
        size_text = head.headers.get("content-length", "")
        if mime not in AUDIO_TYPES or not size_text.isdigit():
            return None
        size = int(size_text)
        if size <= 0 or size > MAX_AUDIO_BYTES:
            return None
        return str(head.url)
