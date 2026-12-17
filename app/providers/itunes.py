import httpx

from app.providers.base import Track

API = "https://itunes.apple.com/search"
TIMEOUT = 9


def parse_rows(rows: list[dict]) -> list[Track]:
    tracks = []
    for row in rows:
        if not isinstance(row, dict) or row.get("kind") != "song":
            continue
        title = row.get("trackName")
        artist = row.get("artistName")
        if not title or not artist:
            continue
        duration_ms = row.get("trackTimeMillis")
        duration = int(duration_ms // 1000) if isinstance(duration_ms, (int, float)) and duration_ms > 0 else None
        tracks.append(Track(
            title=str(title),
            artist=str(artist),
            duration_seconds=duration,
            artwork_url=row.get("artworkUrl100"),
            source="Apple Music catalog",
            source_url=row.get("trackViewUrl") or "https://music.apple.com",
        ))
    return tracks


async def search(query: str) -> list[Track]:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        response = await client.get(
            API,
            params={"term": query, "entity": "song", "limit": 100, "media": "music"},
            headers={"User-Agent": "AURORA-MUSIC/1.0"},
        )
        response.raise_for_status()
        payload = response.json()
    return parse_rows(payload.get("results") or [])
