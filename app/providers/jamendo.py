import re
from urllib.parse import urlparse

import httpx

from app.config import settings
from app.providers.base import Track

API = "https://api.jamendo.com/v3.0"
TIMEOUT = 12


def _safe_url(value: str) -> bool:
    parsed = urlparse(value or "")
    return parsed.scheme == "https" and bool(parsed.netloc)


async def search(query: str) -> list[Track]:
    if not settings.jamendo_client_id:
        return []
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
        response = await client.get(
            f"{API}/tracks/",
            params={
                "client_id": settings.jamendo_client_id,
                "format": "json",
                "limit": 100,
                "search": query,
                "audioformat": "mp32",
                "audiodlformat": "mp32",
                "include": "musicinfo",
            },
        )
        response.raise_for_status()
        rows = response.json().get("results") or []

    tracks = []
    for row in rows:
        if not isinstance(row, dict) or row.get("audiodownload_allowed") is not True:
            continue
        track_id = str(row.get("id") or "")
        if not re.fullmatch(r"[0-9]{1,20}", track_id):
            continue
        title = str(row.get("name") or "").strip()
        if not title:
            continue
        tracks.append(Track(
            title=title[:200],
            artist=str(row.get("artist_name") or "Unknown")[:180],
            duration_seconds=int(row["duration"]) if str(row.get("duration", "")).isdigit() else None,
            artwork_url=row.get("image") if _safe_url(row.get("image", "")) else None,
            source="Jamendo",
            source_url=row.get("shareurl") if _safe_url(row.get("shareurl", "")) else f"https://www.jamendo.com/track/{track_id}",
            downloadable=True,
            download_url=f"/api/download/jamendo/{track_id}",
            provider_track_id=track_id,
        ))
    return tracks


async def resolve_download(track_id: int) -> str | None:
    if not settings.jamendo_client_id or not re.fullmatch(r"[0-9]{1,20}", str(track_id)):
        return None
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
        response = await client.get(
            f"{API}/tracks/file/",
            params={
                "client_id": settings.jamendo_client_id,
                "id": track_id,
                "action": "download",
                "audioformat": "mp32",
            },
        )
        response.raise_for_status()
        destination = str(response.url)
    return destination if _safe_url(destination) else None
