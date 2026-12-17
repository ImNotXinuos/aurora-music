import json
import re
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from app.config import settings
from app.providers.base import Track

API = "https://api.audius.co/v1"
TIMEOUT = 9
LOSSLESS_FORMATS = {"flac", "wav", "wave", "aiff", "alac"}


def _headers() -> dict[str, str]:
    return {"x-api-key": settings.audius_api_key} if settings.audius_api_key else {}


def _dicts(value: Any):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _dicts(child)
    elif isinstance(value, list):
        for child in value:
            yield from _dicts(child)
    elif isinstance(value, str) and value[:1] in "{[":
        try:
            yield from _dicts(json.loads(value))
        except (ValueError, TypeError):
            return


def inspect_quality(payload: Any) -> tuple[int | None, bool]:
    """Read only explicit original-file quality fields; never infer/upsample."""
    bitrate = None
    lossless = False
    for item in _dicts(payload):
        for key in ("bitrate_kbps", "bitrateKbps", "kbps"):
            value = item.get(key)
            if isinstance(value, (int, float)) and value > 0:
                bitrate = max(bitrate or 0, int(value))
        for key in ("bitrate_bps", "bit_rate", "bitrate"):
            value = item.get(key)
            if isinstance(value, (int, float)) and value > 0:
                normalized = int(value / 1000) if value > 10000 else int(value)
                bitrate = max(bitrate or 0, normalized)
            elif isinstance(value, str) and value.isdigit():
                number = int(value)
                normalized = number // 1000 if number > 10000 else number
                bitrate = max(bitrate or 0, normalized)
        fmt = " ".join(
            str(item.get(key, "")) for key in
            ("format", "file_type", "fileType", "codec", "mime_type", "mimeType", "extension")
        ).casefold()
        if any(ext in fmt for ext in LOSSLESS_FORMATS):
            lossless = True
    return bitrate, lossless


def _download_allowed(row: dict) -> bool:
    downloadable = row.get("is_downloadable", row.get("downloadable", False)) is True
    gated = row.get("is_download_gated", row.get("download_gated", False)) is True
    conditions = row.get("download_conditions")
    return downloadable and not gated and not bool(conditions)


async def _inspect_original(client: httpx.AsyncClient, track_ids: list[str]) -> dict[str, tuple[int | None, bool]]:
    if not track_ids:
        return {}
    params = [("id", track_id) for track_id in track_ids] + [("original", "true")]
    response = await client.get(f"{API}/tracks/inspect", params=params)
    response.raise_for_status()
    rows = (response.json().get("data") or [])
    quality: dict[str, tuple[int | None, bool]] = {}
    if isinstance(rows, list):
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            track_id = str(row.get("track_id") or row.get("trackId") or
                           (track_ids[index] if index < len(track_ids) else ""))
            if track_id:
                quality[track_id] = inspect_quality(row)
    elif isinstance(rows, dict):
        for track_id, row in rows.items():
            quality[str(track_id)] = inspect_quality(row)
    return quality


def _popularity(value: Any) -> float | None:
    try:
        count = max(0, int(value or 0))
    except (TypeError, ValueError):
        return None
    if not count:
        return None
    import math
    return min(100.0, math.log10(count + 1) * 14.0)


async def search(query: str) -> list[Track]:
    async with httpx.AsyncClient(timeout=TIMEOUT, headers=_headers()) as client:
        response = await client.get(
            f"{API}/tracks/search",
            params={"query": query, "limit": 100},
        )
        response.raise_for_status()
        rows = (response.json().get("data") or [])
        candidates = [
            row for row in rows
            if isinstance(row, dict) and row.get("id") is not None
            and _download_allowed(row)
        ]
        quality = {}
        if candidates:
            try:
                quality = await _inspect_original(client, [str(row["id"]) for row in candidates])
            except (httpx.HTTPError, ValueError, TypeError):
                quality = {}

    tracks = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        user = row.get("user") or {}
        artwork = row.get("artwork") or {}
        permalink = row.get("permalink") or ""
        source_url = permalink if permalink.startswith("https://") else (
            f"https://audius.co/{permalink.lstrip('/')}" if permalink else "https://audius.co"
        )
        track_id = str(row.get("id") or "")
        bitrate, lossless = quality.get(track_id, (None, False))
        # Accept any original bitrate, including below 256 kbps or unknown.
        # The source must still explicitly permit downloads and must not gate them.
        can_download = bool(track_id) and _download_allowed(row)
        tracks.append(Track(
            title=row.get("title") or "Unknown",
            artist=user.get("name") or user.get("handle") or "Unknown",
            duration_seconds=row.get("duration"),
            artwork_url=(artwork.get("480x480") or artwork.get("150x150")) if isinstance(artwork, dict) else None,
            source="Audius",
            source_url=source_url,
            bitrate_kbps=bitrate,
            downloadable=can_download,
            download_url=f"/api/download/audius/{track_id}" if can_download else None,
            lossless=lossless,
            provider_track_id=track_id or None,
            popularity_score=_popularity(row.get("play_count") or row.get("playCount") or 0),
        ))
    return tracks


async def resolve_verified_download(track_id: str) -> str | None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", track_id):
        return None
    async with httpx.AsyncClient(timeout=TIMEOUT, headers=_headers(), follow_redirects=False) as client:
        metadata_response = await client.get(f"{API}/tracks/{track_id}")
        if metadata_response.status_code != 200:
            return None
        row = metadata_response.json().get("data")
        if isinstance(row, list):
            row = row[0] if row else None
        if not isinstance(row, dict) or not _download_allowed(row):
            return None

        inspect_response = await client.get(
            f"{API}/tracks/{track_id}/inspect", params={"original": "true"}
        )
        if inspect_response.status_code != 200:
            return None
        # Quality is metadata only: do not reject an authorized original for
        # being 128/192 kbps or for missing bitrate metadata.

        download_url = f"{API}/tracks/{track_id}/download"
        # Audius may redirect to its CDN, return a JSON URL, or stream the
        # authorized audio directly with HTTP 200. Support all documented forms.
        async with client.stream("GET", download_url) as download_response:
            if download_response.status_code in (301, 302, 303, 307, 308):
                location = download_response.headers.get("location", "")
                destination = urljoin(str(download_response.url), location)
            elif download_response.status_code == 200:
                content_type = download_response.headers.get("content-type", "").lower()
                if content_type.startswith("audio/") or "octet-stream" in content_type:
                    destination = download_url
                elif "application/json" in content_type:
                    body = await download_response.aread()
                    try:
                        payload = json.loads(body)
                    except (ValueError, TypeError):
                        return None
                    data = payload.get("data") if isinstance(payload, dict) else None
                    if isinstance(data, str):
                        destination = data
                    elif isinstance(data, dict):
                        destination = data.get("url") or data.get("download_url") or data.get("location") or ""
                    else:
                        destination = ""
                else:
                    return None
            else:
                return None

    parsed = urlparse(destination or "")
    if parsed.scheme != "https" or not parsed.netloc:
        return None
    return destination
