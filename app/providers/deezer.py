import httpx

from app.providers.base import Track

API = "https://api.deezer.com"
TIMEOUT = 9


def parse_rows(rows: list[dict]) -> list[Track]:
    tracks = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        artist = row.get("artist") or {}
        album = row.get("album") or {}
        title = row.get("title")
        artist_name = artist.get("name")
        if not title or not artist_name:
            continue
        duration = row.get("duration")
        tracks.append(Track(
            title=str(title),
            artist=str(artist_name),
            duration_seconds=int(duration) if isinstance(duration, (int, float)) and duration > 0 else None,
            artwork_url=album.get("cover_xl") or album.get("cover_big") or album.get("cover_medium"),
            source="Deezer catalog",
            source_url=row.get("link") if isinstance(row.get("link"), str) else "https://www.deezer.com",
            popularity_score=min(100.0, max(0.0, float(row.get("rank") or 0) / 10000.0)),
        ))
    return tracks


async def search(query: str) -> list[Track]:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        response = await client.get(
            f"{API}/search",
            params={"q": query, "limit": 100},
            headers={"User-Agent": "AURORA-MUSIC/1.0"},
        )
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, dict) or payload.get("error"):
        raise RuntimeError("Deezer catalog search unavailable")
    return parse_rows(payload.get("data") or [])
