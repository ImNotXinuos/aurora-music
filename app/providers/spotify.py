import asyncio
import base64
import time

import httpx

from app.config import settings
from app.providers.base import Track

TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
TIMEOUT = 9

_cached_token: str | None = None
_token_expires_at = 0.0
_token_lock = asyncio.Lock()


async def _access_token(client: httpx.AsyncClient) -> str | None:
    global _cached_token, _token_expires_at

    if not (settings.spotify_client_id and settings.spotify_client_secret):
        return None
    now = time.monotonic()
    if _cached_token and now < _token_expires_at:
        return _cached_token

    async with _token_lock:
        now = time.monotonic()
        if _cached_token and now < _token_expires_at:
            return _cached_token
        credentials = base64.b64encode(
            f"{settings.spotify_client_id}:{settings.spotify_client_secret}".encode()
        ).decode("ascii")
        response = await client.post(
            TOKEN_URL,
            data={"grant_type": "client_credentials"},
            headers={
                "Authorization": f"Basic {credentials}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        response.raise_for_status()
        payload = response.json()
        token = payload.get("access_token")
        if not isinstance(token, str) or not token:
            return None
        _cached_token = token
        _token_expires_at = time.monotonic() + max(60, int(payload.get("expires_in") or 3600) - 90)
        return token


async def search(query: str) -> list[Track]:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        token = await _access_token(client)
        if not token:
            return []
        response = await client.get(
            f"{API}/search",
            params={"q": query, "type": "track", "limit": 50},
            headers={"Authorization": f"Bearer {token}"},
        )
        response.raise_for_status()
        payload = response.json()

    tracks = []
    for row in (payload.get("tracks") or {}).get("items", []):
        artists = row.get("artists") or []
        images = (row.get("album") or {}).get("images") or []
        external = row.get("external_urls") or {}
        tracks.append(Track(
            title=row.get("name") or "Unknown",
            artist=", ".join(a.get("name", "") for a in artists) or "Unknown",
            duration_seconds=(row.get("duration_ms") or 0) // 1000 or None,
            artwork_url=images[0].get("url") if images else None,
            source="Spotify",
            source_url=external.get("spotify") or "https://open.spotify.com",
            popularity_score=float(row.get("popularity") or 0),
        ))
    return tracks
