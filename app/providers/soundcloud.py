import httpx
from app.config import settings
from app.providers.base import Track

async def search(query: str) -> list[Track]:
    if not settings.soundcloud_token:
        return []
    headers = {"Authorization": f"OAuth {settings.soundcloud_token}", "accept": "application/json"}
    async with httpx.AsyncClient(timeout=9) as client:
        response = await client.get("https://api.soundcloud.com/tracks", params={"q": query, "limit": 15, "linked_partitioning": "true"}, headers=headers)
        response.raise_for_status()
        payload = response.json()
    rows = payload.get("collection", payload if isinstance(payload, list) else [])
    tracks = []
    for row in rows:
        user = row.get("user") or {}
        artwork = row.get("artwork") or {}
        tracks.append(Track(title=row.get("title") or "Unknown", artist=user.get("username") or "Unknown", duration_seconds=(row.get("duration") or 0) // 1000 or None, artwork_url=artwork.get("url") if isinstance(artwork, dict) else artwork, source="SoundCloud", source_url=row.get("permalink_url") or "https://soundcloud.com"))
    return tracks
