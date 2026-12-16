import httpx

from app.providers.base import Track

API = "https://commons.wikimedia.org/w/api.php"
TIMEOUT = 12
AUDIO_MIMES = {"audio/mpeg", "audio/ogg", "audio/flac", "audio/wav", "audio/x-wav", "audio/aiff"}


def _license_allowed(value: str) -> bool:
    license_url = (value or "").strip().lower()
    return (
        license_url.startswith("https://creativecommons.org/licenses/")
        or license_url.startswith("http://creativecommons.org/licenses/")
        or "creativecommons.org/publicdomain/" in license_url
    )


def _field(extmetadata: dict, key: str) -> str:
    value = extmetadata.get(key) or {}
    return str(value.get("value") or "") if isinstance(value, dict) else ""


async def _page(client: httpx.AsyncClient, pageid: int) -> dict | None:
    response = await client.get(API, params={
        "action": "query", "format": "json", "pageids": pageid,
        "prop": "imageinfo", "iiprop": "url|mime|extmetadata",
    })
    response.raise_for_status()
    pages = response.json().get("query", {}).get("pages", {})
    page = pages.get(str(pageid)) or {}
    info = (page.get("imageinfo") or [{}])[0]
    ext = info.get("extmetadata") or {}
    license_url = _field(ext, "LicenseUrl")
    if info.get("mime") not in AUDIO_MIMES or not _license_allowed(license_url):
        return None
    url = info.get("url")
    if not isinstance(url, str) or not url.startswith("https://upload.wikimedia.org/"):
        return None
    return {"page": page, "info": info, "ext": ext}


async def search(query: str) -> list[Track]:
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": f"filetype:audio {query}", "gsrnamespace": 6,
        "gsrlimit": 15, "prop": "imageinfo",
        "iiprop": "url|mime|extmetadata",
    }
    headers = {"User-Agent": "AURORA-MUSIC/1.0 (music search bot)"}
    async with httpx.AsyncClient(timeout=TIMEOUT, headers=headers) as client:
        response = await client.get(API, params=params)
        response.raise_for_status()
        pages = (response.json().get("query") or {}).get("pages") or {}
        tracks = []
        for raw in pages.values():
            pageid = raw.get("pageid")
            info = (raw.get("imageinfo") or [{}])[0]
            ext = info.get("extmetadata") or {}
            license_url = _field(ext, "LicenseUrl")
            url = info.get("url")
            if (
                not isinstance(pageid, int)
                or info.get("mime") not in AUDIO_MIMES
                or not _license_allowed(license_url)
                or not isinstance(url, str)
                or not url.startswith("https://upload.wikimedia.org/")
            ):
                continue
            title = str(raw.get("title") or "Audio file").removeprefix("File:")
            artist = _field(ext, "Artist") or _field(ext, "Credit") or "Unknown"
            tracks.append(Track(
                title=title,
                artist=artist[:180],
                source="Wikimedia Commons",
                source_url=f"https://commons.wikimedia.org/wiki/{str(raw.get('title') or '').replace(' ', '_')}",
                downloadable=True,
                download_url=f"/api/download/commons/{pageid}",
                provider_track_id=str(pageid),
            ))
    return tracks


async def resolve_download(pageid: int) -> str | None:
    headers = {"User-Agent": "AURORA-MUSIC/1.0 (music search bot)"}
    async with httpx.AsyncClient(timeout=TIMEOUT, headers=headers) as client:
        result = await _page(client, pageid)
    return result["info"]["url"] if result else None
