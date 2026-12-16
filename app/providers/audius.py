import httpx
from app.config import settings
from app.providers.base import Track

async def search(query: str) -> list[Track]:
    headers = {"x-api-key": settings.audius_api_key} if settings.audius_api_key else {}
    async with httpx.AsyncClient(timeout=9) as client:
        response = await client.get("https://api.audius.co/v1/tracks/search", params={"query": query, "limit": 15}, headers=headers)
        response.raise_for_status()
        payload = response.json()
    rows = payload.get("data") or []
    tracks = []
    for row in rows:
        user = row.get("user") or {}
        artwork = row.get("artwork") or {}
        slug = row.get("permalink")
        tracks.append(Track(title=row.get("title") or "Unknown", artist=user.get("name") or "Unknown", duration_seconds=row.get("duration"), artwork_url=artwork.get("480x480") or artwork.get("150x150"), source="Audius", source_url=f"https://audius.co{slug}" if slug else "https://audius.co"))
    return tracks
