import re
from urllib.parse import urlparse

import httpx

from app.providers.base import Track

API = "https://api.openverse.org/v1"
TIMEOUT = 12
LICENSE_PREFIXES = (
    "https://creativecommons.org/licenses/",
    "http://creativecommons.org/licenses/",
)
AUDIO_TYPES = {"mp3", "ogg", "oga", "flac", "wav", "m4a", "aiff"}


def _allowed_license(value: str) -> bool:
    license_url = (value or "").strip().lower()
    return license_url.startswith(LICENSE_PREFIXES) or "creativecommons.org/publicdomain/" in license_url


def _safe_audio_url(value: str | None) -> bool:
    if not isinstance(value, str):
        return False
    parsed = urlparse(value)
    return parsed.scheme == "https" and bool(parsed.netloc)


async def search(query: str) -> list[Track]:
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
        response = await client.get(
            f"{API}/audio/",
            params={
                "q": query,
                "page_size": 50,
                "license_type": "all-cc",
                "filter_dead": "true",
                "mature": "false",
            },
            headers={"User-Agent": "AURORA-MUSIC/1.0 (open audio search)"},
        )
        response.raise_for_status()
        rows = response.json().get("results") or []

    tracks = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        identifier = str(row.get("id") or "")
        url = row.get("url")
        if (
            not identifier
            or not _allowed_license(row.get("license_url"))
            or not _safe_audio_url(url)
            or str(row.get("filetype") or "").lower() not in AUDIO_TYPES
        ):
            continue
        title = str(row.get("title") or "").strip()
        if not title:
            continue
        duration_ms = row.get("duration")
        duration = int(duration_ms / 1000) if isinstance(duration_ms, (int, float)) and duration_ms > 0 else None
        bitrate = row.get("bit_rate")
        bitrate_kbps = int(bitrate / 1000) if isinstance(bitrate, (int, float)) and bitrate > 0 else None
        landing = row.get("foreign_landing_url") or row.get("detail_url") or "https://openverse.org"
        tracks.append(Track(
            title=title[:200],
            artist=str(row.get("creator") or "Unknown")[:180],
            duration_seconds=duration,
            artwork_url=row.get("thumbnail"),
            source=f"Openverse ({row.get('provider') or row.get('source') or 'open catalogue'})",
            source_url=landing if _safe_audio_url(landing) else "https://openverse.org",
            bitrate_kbps=bitrate_kbps,
            downloadable=True,
            download_url=f"/api/download/openverse/{identifier}",
            lossless=str(row.get("filetype") or "").lower() in {"flac", "wav", "aiff"},
            provider_track_id=identifier,
        ))
    return tracks


async def resolve_download(identifier: str) -> str | None:
    if not re.fullmatch(r"[0-9a-fA-F-]{20,60}", identifier):
        return None
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
        response = await client.get(
            f"{API}/audio/{identifier}/",
            headers={"User-Agent": "AURORA-MUSIC/1.0 (open audio search)"},
        )
        if response.status_code != 200:
            return None
        row = response.json()
    url = row.get("url")
    if (
        not isinstance(row, dict)
        or not _allowed_license(row.get("license_url"))
        or not _safe_audio_url(url)
        or str(row.get("filetype") or "").lower() not in AUDIO_TYPES
    ):
        return None
    return url
