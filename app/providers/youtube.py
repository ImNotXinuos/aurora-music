import re

import httpx

from app.config import settings
from app.providers.base import Track

API = "https://www.googleapis.com/youtube/v3"
TIMEOUT = 9
_DURATION = re.compile(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$")


def parse_duration(value: str | None) -> int | None:
    """Convert YouTube ISO-8601 contentDetails.duration to seconds."""
    if not isinstance(value, str):
        return None
    match = _DURATION.fullmatch(value)
    if not match:
        return None
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    total = hours * 3600 + minutes * 60 + seconds
    return total or None


async def search(query: str) -> list[Track]:
    if not settings.youtube_api_key:
        return []

    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        response = await client.get(
            f"{API}/search",
            params={
                "key": settings.youtube_api_key,
                "part": "snippet",
                "q": query,
                "type": "video",
                "videoCategoryId": "10",
                "maxResults": 50,
                "safeSearch": "none",
            },
        )
        response.raise_for_status()
        payload = response.json()

        rows = payload.get("items") or []
        video_ids = [
            (row.get("id") or {}).get("videoId")
            for row in rows
            if isinstance(row, dict) and (row.get("id") or {}).get("videoId")
        ]
        durations: dict[str, int] = {}
        popularity: dict[str, float] = {}
        if video_ids:
            details_response = await client.get(
                f"{API}/videos",
                params={
                    "key": settings.youtube_api_key,
                    "part": "contentDetails,statistics",
                    "id": ",".join(video_ids),
                },
            )
            details_response.raise_for_status()
            for item in details_response.json().get("items") or []:
                video_id = item.get("id")
                details = item.get("contentDetails") or {}
                duration = parse_duration(details.get("duration"))
                if video_id and duration:
                    durations[video_id] = duration
                stats = item.get("statistics") or {}
                try:
                    views = max(0, int(stats.get("viewCount") or 0))
                except (TypeError, ValueError):
                    views = 0
                if video_id and views:
                    import math
                    popularity[video_id] = min(100.0, math.log10(views + 1) * 12.5)

    tracks = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        snippet = row.get("snippet") or {}
        video_id = (row.get("id") or {}).get("videoId")
        if not video_id:
            continue
        thumbs = snippet.get("thumbnails") or {}
        thumb = thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}
        tracks.append(Track(
            title=snippet.get("title") or "Unknown",
            artist=snippet.get("channelTitle") or "Unknown",
            duration_seconds=durations.get(video_id),
            artwork_url=thumb.get("url"),
            source="YouTube",
            source_url=f"https://www.youtube.com/watch?v={video_id}",
            popularity_score=popularity.get(video_id),
        ))
    return tracks
