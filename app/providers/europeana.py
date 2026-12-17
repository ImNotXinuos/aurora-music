import asyncio
import base64
import re
from urllib.parse import urlparse

import httpx

from app.config import settings
from app.providers.base import Track

API = "https://api.europeana.eu/record/v2"
TIMEOUT = 15
AUDIO_EXTENSIONS = (".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aiff", ".aif")
OPEN_RIGHTS = ("creativecommons.org/publicdomain/", "creativecommons.org/licenses/by/", "creativecommons.org/licenses/by-sa/")


def _values(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(x) for x in value if x]
    return []


def _record_key(dataset: str, record: str) -> str:
    raw = f"{dataset}|{record}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_key(value: str) -> tuple[str, str] | None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,300}", value or ""):
        return None
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode("utf-8")
        dataset, record = raw.split("|", 1)
    except (ValueError, UnicodeDecodeError):
        return None
    if not dataset or not record or "/" in dataset or "/" in record:
        return None
    return dataset, record


def _rights_open(row: dict) -> bool:
    rights = " ".join(_values(row.get("edmRights") or row.get("rights"))).casefold()
    return any(marker in rights for marker in OPEN_RIGHTS)


def _media_url(row: dict) -> str | None:
    values = _values(row.get("edmIsShownBy"))
    for value in values:
        parsed = urlparse(value)
        if parsed.scheme == "https" and parsed.netloc and parsed.path.casefold().endswith(AUDIO_EXTENSIONS):
            return value
    return None


async def _verify(client: httpx.AsyncClient, url: str) -> bool:
    try:
        response = await client.head(url)
        if response.status_code >= 400:
            return False
        mime = response.headers.get("content-type", "").split(";", 1)[0].lower()
        size = response.headers.get("content-length", "")
        return (
            (mime.startswith("audio/") or mime == "application/octet-stream")
            and size.isdigit()
            and 0 < int(size) <= 48 * 1024 * 1024
        )
    except (httpx.HTTPError, ValueError):
        return False


async def _record(client: httpx.AsyncClient, dataset: str, record: str) -> dict | None:
    response = await client.get(
        f"{API}/{dataset}/{record}.json",
        params={"wskey": settings.europeana_api_key, "profile": "rich"},
    )
    if response.status_code >= 400:
        return None
    payload = response.json()
    row = payload.get("object") or payload
    if not isinstance(row, dict) or not _rights_open(row):
        return None
    media = _media_url(row)
    if not media or not await _verify(client, media):
        return None
    return row


async def search(query: str) -> list[Track]:
    if not settings.europeana_api_key:
        return []
    headers = {"User-Agent": "AURORA-MUSIC/1.0 (Europeana API client)"}
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True, headers=headers) as client:
        response = await client.get(
            f"{API}/search.json",
            params={
                "wskey": settings.europeana_api_key,
                "query": query,
                "reusability": "open",
                "media": "true",
                "qf": "TYPE:SOUND",
                "rows": 20,
                "profile": "rich",
            },
        )
        response.raise_for_status()
        items = response.json().get("items") or []
        semaphore = asyncio.Semaphore(6)

        async def inspect(item):
            europeana_id = str(item.get("id") or "").strip("/")
            parts = europeana_id.split("/", 1)
            if len(parts) != 2:
                return None
            dataset, record = parts
            if not dataset or not record or "/" in dataset or "/" in record:
                return None
            async with semaphore:
                try:
                    row = await _record(client, dataset, record)
                except (httpx.HTTPError, ValueError, TypeError):
                    return None
            if not row:
                return None
            titles = _values(row.get("title") or item.get("title"))
            creators = _values(row.get("dcCreator") or item.get("dcCreator"))
            title = titles[0] if titles else ""
            if not title:
                return None
            artist = creators[0] if creators else "Europeana collection"
            return Track(
                title=title[:200],
                artist=artist[:180],
                source="Europeana",
                source_url=f"https://www.europeana.eu/en/item/{dataset}/{record}",
                downloadable=True,
                download_url=f"/api/download/europeana/{_record_key(dataset, record)}",
                provider_track_id=_record_key(dataset, record),
            )

        rows = await asyncio.gather(*(inspect(item) for item in items if isinstance(item, dict)))
        return [row for row in rows if row]


async def resolve_download(record_key: str) -> str | None:
    if not settings.europeana_api_key:
        return None
    decoded = _decode_key(record_key)
    if not decoded:
        return None
    headers = {"User-Agent": "AURORA-MUSIC/1.0 (Europeana API client)"}
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True, headers=headers) as client:
        try:
            row = await _record(client, *decoded)
        except (httpx.HTTPError, ValueError, TypeError):
            return None
    return _media_url(row) if row else None
