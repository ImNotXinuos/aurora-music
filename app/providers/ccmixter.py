import re
import xml.etree.ElementTree as ET
from urllib.parse import quote, urlparse

import httpx

from app.providers.base import Track

API = "https://ccmixter.org/api/pool"
TIMEOUT = 12
USER_AGENT = "AURORA-MUSIC/1.0 (ccMixter public RSS API)"


def _text(element, name: str) -> str:
    for child in list(element):
        if child.tag.rsplit("}", 1)[-1].lower() == name.lower():
            return (child.text or "").strip()
    return ""


def _enclosure(element) -> str | None:
    for child in list(element):
        if child.tag.rsplit("}", 1)[-1].lower() == "enclosure":
            value = child.attrib.get("url", "")
            parsed = urlparse(value)
            if parsed.scheme == "https" and parsed.netloc:
                return value
    return None


def _track_reference(guid: str) -> tuple[str, str] | None:
    parsed = urlparse(guid.strip())
    if parsed.scheme not in {"http", "https"} or parsed.hostname not in {"ccmixter.org", "www.ccmixter.org"}:
        return None
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) != 3 or parts[0] != "files":
        return None
    username, upload_id = parts[1], parts[2]
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", username) or not upload_id.isdigit():
        return None
    return username, upload_id


def _parse_feed(content: bytes) -> list[Track]:
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return []
    tracks = []
    for item in root.iter():
        if item.tag.rsplit("}", 1)[-1].lower() != "item":
            continue
        guid = _text(item, "guid")
        reference = _track_reference(guid)
        audio_url = _enclosure(item)
        title = _text(item, "title")
        if not reference or not audio_url or not title:
            continue
        username, upload_id = reference
        artist = _text(item, "author") or _text(item, "creator") or username
        duration_text = _text(item, "duration")
        duration = None
        if duration_text.isdigit():
            duration = int(duration_text)
        tracks.append(Track(
            title=title[:200],
            artist=artist[:180],
            duration_seconds=duration,
            source="ccMixter",
            source_url=f"https://ccmixter.org/files/{quote(username, safe='')}/{upload_id}",
            downloadable=True,
            download_url=f"/api/download/ccmixter/{username}.{upload_id}",
            provider_track_id=f"{username}.{upload_id}",
        ))
    return tracks


async def search(query: str) -> list[Track]:
    async with httpx.AsyncClient(
        timeout=TIMEOUT,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        response = await client.get(
            f"{API}/search",
            params={"query": query, "type": "any", "limit": 50, "format": "rss"},
        )
        response.raise_for_status()
        return _parse_feed(response.content)


async def resolve_download(track_reference: str) -> str | None:
    match = re.fullmatch(r"([A-Za-z0-9_.-]{1,80})\.([0-9]{1,20})", track_reference or "")
    if not match:
        return None
    username, upload_id = match.groups()
    guid = f"https://ccmixter.org/files/{username}/{upload_id}"
    async with httpx.AsyncClient(
        timeout=TIMEOUT,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        response = await client.get(f"{API}/file", params={"guid": guid})
        response.raise_for_status()
    rows = _parse_feed(response.content)
    for row in rows:
        if row.provider_track_id == track_reference and row.download_url:
            # Resolve the original enclosure from the single-item pool feed.
            try:
                root = ET.fromstring(response.content)
            except ET.ParseError:
                return None
            for item in root.iter():
                if item.tag.rsplit("}", 1)[-1].lower() == "item":
                    candidate = _enclosure(item)
                    if candidate:
                        return candidate
    return None
