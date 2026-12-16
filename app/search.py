import re
from collections import defaultdict
from app.providers.base import Track

MIN_BITRATE_KBPS = 256

def normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9а-я]+", " ", value.casefold()).strip()

def identity(track: Track) -> str:
    return normalize(track.title) + "::" + normalize(track.artist)

def merge_tracks(groups: list[list[Track]]) -> list[dict]:
    merged: dict[str, list[Track]] = defaultdict(list)
    for group in groups:
        for track in group:
            merged[identity(track)].append(track)
    results = []
    for key, versions in merged.items():
        best = max(versions, key=lambda t: (t.lossless, t.bitrate_kbps or 0, bool(t.artwork_url)))
        options = [t for t in versions if t.downloadable and (t.lossless or (t.bitrate_kbps or 0) >= MIN_BITRATE_KBPS) and t.download_url]
        results.append({"id": key, "title": best.title, "artist": best.artist, "duration_seconds": best.duration_seconds, "artwork_url": best.artwork_url, "sources": [{"name": t.source, "url": t.source_url} for t in versions], "download_options": [{"source": t.source, "bitrate_kbps": t.bitrate_kbps, "lossless": t.lossless, "url": t.download_url} for t in options]})
    return results
