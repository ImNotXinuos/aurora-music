import asyncio
import re
from urllib.parse import urlparse

import httpx

from app.providers.base import Track

API = "https://www.loc.gov"
TIMEOUT = 15
AUDIO_EXTENSIONS = (".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aiff", ".aif")
ALLOWED_RIGHTS = ("public domain", "no known restrictions", "no known copyright restrictions")


def _rights_allowed(item: dict) -> bool:
    values = []
    for key in ("rights", "rights_advisory", "rights_information", "access_restricted"):
        value = item.get(key)
        if isinstance(value, str):
            values.append(value)
        elif isinstance(value, list):
            values.extend(str(x) for x in value)
    text = " ".join(values).casefold()
    return any(term in text for term in ALLOWED_RIGHTS)


def _item_path(value: str) -> str | None:
    parsed = urlparse(value or "")
    if parsed.hostname not in {"loc.gov", "www.loc.gov"}:
        return None
    match = re.fullmatch(r"/item/([A-Za-z0-9._-]+)/?", parsed.path)
    return match.group(1) if match else None


def _audio_files(value):
    found = []
    if isinstance(value, dict):
        if value.get("rights_restricted") is True or value.get("download_restricted") is True or value.get("canDownload") is False:
            return found
        for key, child in value.items():
            if key in {"url", "download", "href", "filename"} and isinstance(child, str):
                parsed = urlparse(child)
                path = parsed.path.casefold()
                if parsed.scheme == "https" and parsed.hostname in {"loc.gov", "www.loc.gov", "tile.loc.gov"} and path.endswith(AUDIO_EXTENSIONS):
                    size = None
                    for size_key in ("size", "filesize", "file_size"):
                        raw = value.get(size_key)
                        if isinstance(raw, (int, float)) and raw > 0:
                            size = int(raw)
                            break
                    found.append((child, size))
            else:
                found.extend(_audio_files(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(_audio_files(child))
    return found


async def _item_details(client: httpx.AsyncClient, item_path: str) -> tuple[dict, list[tuple[str, int | None]]]:
    response = await client.get(f"{API}/item/{item_path}/", params={"fo": "json"})
    response.raise_for_status()
    payload = response.json()
    item = payload.get("item") if isinstance(payload.get("item"), dict) else payload
    if not _rights_allowed(item):
        return item, []
    files = _audio_files(payload.get("resources") or payload)

    async def verify_file(candidate):
        url, declared_size = candidate
        if declared_size is not None and (declared_size <= 0 or declared_size > 48 * 1024 * 1024):
            return None
        try:
            head = await client.head(url)
            if head.status_code >= 400:
                return None
            mime = head.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            size_text = head.headers.get("content-length", "")
            size = int(size_text) if size_text.isdigit() else declared_size
            if not mime.startswith("audio/") or size is None or size <= 0 or size > 48 * 1024 * 1024:
                return None
            return (url, size)
        except (httpx.HTTPError, ValueError):
            return None

    verified = await asyncio.gather(*(verify_file(candidate) for candidate in files[:8]))
    files = [row for row in verified if row]
    files.sort(key=lambda row: (0 if row[0].casefold().endswith(".mp3") else 1, row[1], row[0]))
    return item, files


async def search(query: str) -> list[Track]:
    headers = {"User-Agent": "AURORA-MUSIC/1.0 (Library of Congress API client)"}
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True, headers=headers) as client:
        response = await client.get(
            f"{API}/audio/",
            params={"q": query, "fo": "json", "c": 5, "sp": 1},
        )
        response.raise_for_status()
        rows = response.json().get("results") or []
        semaphore = asyncio.Semaphore(5)

        async def resolve(row):
            item_path = _item_path(str(row.get("id") or ""))
            if not item_path:
                return None
            async with semaphore:
                try:
                    item, files = await _item_details(client, item_path)
                except Exception:
                    return None
            if not files:
                return None
            title = str(item.get("title") or row.get("title") or "").strip()
            if not title:
                return None
            creators = item.get("contributor") or item.get("creator") or row.get("contributor") or []
            if isinstance(creators, list):
                artist = ", ".join(str(x) for x in creators[:3] if x) or "Library of Congress"
            else:
                artist = str(creators or "Library of Congress")
            return Track(
                title=title[:200],
                artist=artist[:180],
                source="Library of Congress",
                source_url=f"{API}/item/{item_path}/",
                downloadable=True,
                download_url=f"/api/download/loc/{item_path}",
                provider_track_id=item_path,
            )

        results = await asyncio.gather(*(resolve(row) for row in rows if isinstance(row, dict)))
        return [track for track in results if track]


async def resolve_download(item_path: str) -> str | None:
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", item_path or ""):
        return None
    headers = {"User-Agent": "AURORA-MUSIC/1.0 (Library of Congress API client)"}
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True, headers=headers) as client:
        try:
            _, files = await _item_details(client, item_path)
        except Exception:
            return None
    return files[0][0] if files else None
