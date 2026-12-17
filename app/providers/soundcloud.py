import asyncio
import base64
import time

import httpx

from app.config import settings
from app.providers.base import Track

API = "https://api.soundcloud.com"
TOKEN_URL = "https://secure.soundcloud.com/oauth/token"
TIMEOUT = 9

_cached_token: str | None = None
_token_expires_at = 0.0
_token_lock = asyncio.Lock()


async def _access_token(client: httpx.AsyncClient) -> str | None:
    """Use a configured token or cache an app token for public catalogue search."""
    global _cached_token, _token_expires_at

    if settings.soundcloud_token:
        return settings.soundcloud_token
    if not (settings.soundcloud_client_id and settings.soundcloud_client_secret):
        return None

    now = time.monotonic()
    if _cached_token and now < _token_expires_at:
        return _cached_token

    async with _token_lock:
        now = time.monotonic()
        if _cached_token and now < _token_expires_at:
            return _cached_token

        raw = f"{settings.soundcloud_client_id}:{settings.soundcloud_client_secret}".encode()
        basic = base64.b64encode(raw).decode("ascii")
        response = await client.post(
            TOKEN_URL,
            data={"grant_type": "client_credentials"},
            headers={
                "Authorization": f"Basic {basic}",
                "Content-Type": "application/x-www-form-urlencoded",
                "accept": "application/json",
            },
        )
        response.raise_for_status()
        payload = response.json()
        token = payload.get("access_token")
        if not isinstance(token, str) or not token:
            return None
        expires_in = max(300, int(payload.get("expires_in") or 3600))
        _cached_token = token
        _token_expires_at = time.monotonic() + expires_in - 90
        return token


async def search(query: str) -> list[Track]:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        token = await _access_token(client)
        if not token:
            return []
        response = await client.get(
            f"{API}/tracks",
            params={
                "q": query,
                "limit": 50,
                "linked_partitioning": "true",
                "access": "playable",
            },
            headers={
                "Authorization": f"OAuth {token}",
                "accept": "application/json",
            },
        )
        response.raise_for_status()
        payload = response.json()

    rows = payload.get("collection", payload if isinstance(payload, list) else [])
    tracks = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        user = row.get("user") or {}
        artwork = row.get("artwork") or {}
        artwork_url = artwork.get("url") if isinstance(artwork, dict) else None
        duration_ms = row.get("duration")
        duration = int(duration_ms // 1000) if isinstance(duration_ms, (int, float)) and duration_ms > 0 else None
        permalink = row.get("permalink_url")
        tracks.append(Track(
            title=row.get("title") or "Unknown",
            artist=user.get("username") or "Unknown",
            duration_seconds=duration,
            artwork_url=artwork_url,
            source="SoundCloud",
            source_url=permalink if isinstance(permalink, str) and permalink.startswith("https://") else "https://soundcloud.com",
        ))
    return tracks
