import re
from urllib.parse import urlparse

import httpx

from app.config import settings
from app.providers.base import Track

API = "https://freesound.org/apiv2"
TIMEOUT = 12
ALLOWED_LICENSES = {
    "http://creativecommons.org/licenses/by/3.0/",
    "https://creativecommons.org/licenses/by/3.0/",
    "http://creativecommons.org/licenses/by/4.0/",
    "https://creativecommons.org/licenses/by/4.0/",
    "http://creativecommons.org/publicdomain/zero/1.0/",
    "https://creativecommons.org/publicdomain/zero/1.0/",
}


def _safe_url(value: str) -> bool:
    parsed = urlparse(value or "")
    return parsed.scheme == "https" and bool(parsed.netloc)


def _track(row: dict) -> Track | None:
    sound_id = str(row.get("id") or "")
    previews = row.get("previews") or {}
    preview = previews.get("preview-hq-mp3") or previews.get("preview-lq-mp3")
    license_url = str(row.get("license") or "")
    title = str(row.get("name") or "").strip()
    if (
        not re.fullmatch(r"[0-9]{1,20}", sound_id)
        or not title
        or license_url not in ALLOWED_LICENSES
        or not _safe_url(preview)
    ):
        return None
    return Track(
        title=title[:200],
        artist=str(row.get("username") or "Unknown")[:180],
        duration_seconds=int(row["duration"]) if isinstance(row.get("duration"), (int, float)) and row["duration"] > 0 else None,
        artwork_url=None,
        source="Freesound · MP3 preview",
        source_url=f"https://freesound.org/s/{sound_id}/",
        downloadable=True,
        download_url=f"/api/download/freesound/{sound_id}",
        provider_track_id=sound_id,
    )


async def search(query: str) -> list[Track]:
    if not settings.freesound_api_key:
        return []
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        response = await client.get(
            f"{API}/search/text/",
            params={
                "query": query,
                "token": settings.freesound_api_key,
                "page_size": 50,
                "fields": "id,name,username,duration,previews,license",
            },
        )
        response.raise_for_status()
        rows = response.json().get("results") or []
    return [track for row in rows if isinstance(row, dict) and (track := _track(row))]


async def resolve_download(sound_id: int) -> str | None:
    if not settings.freesound_api_key or not re.fullmatch(r"[0-9]{1,20}", str(sound_id)):
        return None
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        response = await client.get(
            f"{API}/sounds/{sound_id}/",
            params={
                "token": settings.freesound_api_key,
                "fields": "id,previews,license",
            },
        )
        if response.status_code != 200:
            return None
        row = response.json()
    if str(row.get("license") or "") not in ALLOWED_LICENSES:
        return None
    previews = row.get("previews") or {}
    destination = previews.get("preview-hq-mp3") or previews.get("preview-lq-mp3")
    return destination if _safe_url(destination) else None
