import asyncio
from urllib.parse import quote

import httpx

from app.providers.base import Track

SEARCH_API = "https://archive.org/advancedsearch.php"
METADATA_API = "https://archive.org/metadata"
TIMEOUT = 12
AUDIO_EXTENSIONS = {".mp3", ".flac", ".wav", ".ogg", ".oga", ".m4a", ".aiff"}


def _license_allowed(value: str) -> bool:
    license_url = (value or "").strip().lower()
    return (
        license_url.startswith("https://creativecommons.org/licenses/")
        or license_url.startswith("http://creativecommons.org/licenses/")
        or "creativecommons.org/publicdomain/" in license_url
        or "archive.org/details/" in license_url and "public domain" in license_url
    )


def _audio_file(files: list[dict]) -> dict | None:
    candidates = []
    for item in files:
        name = str(item.get("name") or "")
        lower = name.lower()
        if item.get("private") == "true" or not any(lower.endswith(ext) for ext in AUDIO_EXTENSIONS):
            continue
        try:
            size = int(item.get("size") or 0)
        except (TypeError, ValueError):
            continue
        # Never offer an oversized source and then make the user wait for transcoding.
        # Only return a pre-existing compact rendition that fits Telegram's upload limit.
        if size <= 0 or size > 48 * 1024 * 1024:
            continue
        extension_rank = 0 if lower.endswith(".mp3") else 1 if lower.endswith((".m4a", ".ogg", ".oga")) else 2
        original_rank = 0 if str(item.get("source") or "").lower() == "original" else 1
        candidates.append(((extension_rank, size, original_rank), item))
    return min(candidates, key=lambda pair: pair[0])[1] if candidates else None

async def _metadata(client: httpx.AsyncClient, identifier: str) -> tuple[dict, dict] | None:
    response = await client.get(f"{METADATA_API}/{quote(identifier, safe='')}")
    response.raise_for_status()
    payload = response.json()
    metadata = payload.get("metadata") or {}
    license_url = metadata.get("licenseurl") or metadata.get("license_url") or ""
    if not _license_allowed(str(license_url)):
        return None
    audio = _audio_file(payload.get("files") or [])
    if not audio:
        return None
    return metadata, audio


async def search(query: str) -> list[Track]:
    params = {
        "q": f'mediatype:audio AND (licenseurl:*creativecommons.org* OR licenseurl:*publicdomain*) AND ({query})',
        "fl[]": ["identifier", "title", "creator", "year"],
        "rows": 100,
        "page": 1,
        "output": "json",
    }
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
        response = await client.get(SEARCH_API, params=params)
        response.raise_for_status()
        docs = response.json().get("response", {}).get("docs", [])
        semaphore = asyncio.Semaphore(5)

        async def inspect(doc):
            identifier = str(doc.get("identifier") or "")
            if not identifier:
                return None
            async with semaphore:
                try:
                    result = await _metadata(client, identifier)
                except (httpx.HTTPError, ValueError, TypeError):
                    return None
            if not result:
                return None
            metadata, audio = result
            title = metadata.get("title") or doc.get("title") or identifier
            creator = metadata.get("creator") or doc.get("creator") or "Unknown"
            if isinstance(creator, list):
                creator = ", ".join(str(item) for item in creator[:3])
            return Track(
                title=str(title),
                artist=str(creator),
                source="Internet Archive",
                source_url=f"https://archive.org/details/{quote(identifier, safe='')}",
                downloadable=True,
                download_url=f"/api/download/archive/{quote(identifier, safe='')}",
                provider_track_id=identifier,
            )

        rows = await asyncio.gather(*(inspect(doc) for doc in docs))
    return [row for row in rows if row]


async def resolve_download(identifier: str) -> str | None:
    if not identifier or len(identifier) > 180 or "/" in identifier or "\\\\" in identifier:
        return None
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
        result = await _metadata(client, identifier)
    if not result:
        return None
    _, audio = result
    name = str(audio.get("name") or "")
    if not name or name.startswith("/") or ".." in name.split("/"):
        return None
    return f"https://archive.org/download/{quote(identifier, safe='')}/{quote(name, safe='/')}"
