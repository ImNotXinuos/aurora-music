import asyncio
import re
from difflib import SequenceMatcher
from app.providers.base import Track
from app.providers import audius, soundcloud, youtube, spotify

MIN_BITRATE_KBPS = 256
PROVIDERS = (audius.search, soundcloud.search, youtube.search, spotify.search)

def normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9а-я]+", " ", value.casefold()).strip()

def identity(track: Track) -> str:
    return normalize(track.title) + "::" + normalize(track.artist)

def same_track(a: Track, b: Track) -> bool:
    if identity(a) == identity(b): return True
    return SequenceMatcher(None, normalize(a.title), normalize(b.title)).ratio() >= 0.94 and SequenceMatcher(None, normalize(a.artist), normalize(b.artist)).ratio() >= 0.88

def merge_tracks(groups: list[list[Track]]) -> list[dict]:
    merged: list[list[Track]] = []
    for group in groups:
        for track in group:
            match = next((bucket for bucket in merged if same_track(bucket[0], track)), None)
            if match is None: merged.append([track])
            else: match.append(track)
    results = []
    for versions in merged:
        best = max(versions, key=lambda t: (t.lossless, t.bitrate_kbps or 0, bool(t.artwork_url)))
        options = [t for t in versions if t.downloadable and (t.lossless or (t.bitrate_kbps or 0) >= MIN_BITRATE_KBPS) and t.download_url]
        results.append({"id": identity(best), "title": best.title, "artist": best.artist, "duration_seconds": best.duration_seconds, "artwork_url": best.artwork_url, "sources": [{"name": t.source, "url": t.source_url} for t in versions], "download_options": [{"source": t.source, "bitrate_kbps": t.bitrate_kbps, "lossless": t.lossless, "url": t.download_url} for t in options]})
    return results

async def search_tracks(query: str) -> list[dict]:
    query = query.strip()
    if not query: return []
    responses = await asyncio.gather(*(provider(query) for provider in PROVIDERS), return_exceptions=True)
    return merge_tracks([result for result in responses if isinstance(result, list)])
