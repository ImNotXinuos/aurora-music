import base64
import httpx
from app.config import settings
from app.providers.base import Track

async def search(query: str) -> list[Track]:
    if not settings.spotify_client_id or not settings.spotify_client_secret:
        return []
    credentials = base64.b64encode(f"{settings.spotify_client_id}:{settings.spotify_client_secret}".encode()).decode()
    async with httpx.AsyncClient(timeout=9) as client:
        token_response = await client.post("https://accounts.spotify.com/api/token", data={"grant_type": "client_credentials"}, headers={"Authorization": f"Basic {credentials}"})
        token_response.raise_for_status()
        token = token_response.json()["access_token"]
        response = await client.get("https://api.spotify.com/v1/search", params={"q": query, "type": "track", "limit": 10}, headers={"Authorization": f"Bearer {token}"})
        response.raise_for_status()
        payload = response.json()
    tracks = []
    for row in (payload.get("tracks") or {}).get("items", []):
        artists = row.get("artists") or []
        images = (row.get("album") or {}).get("images") or []
        tracks.append(Track(title=row.get("name") or "Unknown", artist=", ".join(a.get("name", "") for a in artists), duration_seconds=(row.get("duration_ms") or 0) // 1000 or None, artwork_url=images[0].get("url") if images else None, source="Spotify", source_url=row.get("external_urls", {}).get("spotify") or "https://open.spotify.com"))
    return tracks
