import httpx
from app.config import settings
from app.providers.base import Track

async def search(query: str) -> list[Track]:
    if not settings.youtube_api_key:
        return []
    async with httpx.AsyncClient(timeout=9) as client:
        response = await client.get("https://www.googleapis.com/youtube/v3/search", params={"key": settings.youtube_api_key, "part": "snippet", "q": query, "type": "video", "videoCategoryId": "10", "maxResults": 10})
        response.raise_for_status()
        payload = response.json()
    tracks = []
    for row in payload.get("items", []):
        snippet = row.get("snippet") or {}
        video_id = (row.get("id") or {}).get("videoId")
        if not video_id:
            continue
        thumbs = snippet.get("thumbnails") or {}
        thumb = thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}
        tracks.append(Track(title=snippet.get("title") or "Unknown", artist=snippet.get("channelTitle") or "Unknown", artwork_url=thumb.get("url"), source="YouTube", source_url=f"https://www.youtube.com/watch?v={video_id}"))
    return tracks
