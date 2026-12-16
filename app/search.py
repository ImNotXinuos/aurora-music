import asyncio
import re
from difflib import SequenceMatcher

from app.config import settings
from app.providers.base import Track
from app.providers import audius, deezer, itunes, soundcloud, youtube, spotify

MIN_BITRATE_KBPS = 256
PROVIDER_TIMEOUT_SECONDS = 12
PROVIDERS = (
    ("Apple Music catalog", itunes.search, True),
    ("Deezer catalog", deezer.search, True),
    ("Audius", audius.search, True),
    ("SoundCloud", soundcloud.search, bool(
        settings.soundcloud_token or
        (settings.soundcloud_client_id and settings.soundcloud_client_secret)
    )),
    ("YouTube", youtube.search, bool(settings.youtube_api_key)),
    ("Spotify", spotify.search, bool(settings.spotify_client_id and settings.spotify_client_secret)),
)


def normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9а-я]+", " ", value.casefold()).strip()


def identity(track: Track) -> str:
    return normalize(track.title) + "::" + normalize(track.artist)


def same_track(a: Track, b: Track) -> bool:
    if identity(a) == identity(b):
        return True
    return (
        SequenceMatcher(None, normalize(a.title), normalize(b.title)).ratio() >= 0.94
        and SequenceMatcher(None, normalize(a.artist), normalize(b.artist)).ratio() >= 0.88
    )


def _token_coverage(tokens: list[str], field: str) -> float:
    field_tokens = set(normalize(field).split())
    if not tokens:
        return 0.0
    return sum(token in field_tokens for token in tokens) / len(tokens)


def relevance_score(query: str, track: dict) -> float:
    """Rank exact song/artist matches ahead of loose catalogue matches."""
    q = normalize(query)
    tokens = q.split()
    title = normalize(track.get("title", ""))
    artist = normalize(track.get("artist", ""))
    if not tokens:
        return 0.0

    title_coverage = _token_coverage(tokens, title)
    artist_coverage = _token_coverage(tokens, artist)
    combined_coverage = _token_coverage(tokens, f"{title} {artist}")
    score = combined_coverage * 5.0
    score += title_coverage * 2.0
    score += artist_coverage * 2.5

    if q == title:
        score += 8.0
    elif q and q in title:
        score += 4.0
    if q == artist:
        score += 7.0
    elif q and q in artist:
        score += 3.5

    if title_coverage > 0 and artist_coverage > 0:
        score += 2.0
    return score


def merge_tracks(groups: list[list[Track]], query: str = "") -> list[dict]:
    merged: list[list[Track]] = []
    for group in groups:
        for track in group:
            match = next((bucket for bucket in merged if same_track(bucket[0], track)), None)
            if match is None:
                merged.append([track])
            else:
                match.append(track)

    results = []
    for versions in merged:
        best = max(versions, key=lambda t: (t.lossless, t.bitrate_kbps or 0, bool(t.artwork_url)))
        options = [
            t for t in versions
            if t.downloadable
            and (t.lossless or (t.bitrate_kbps or 0) >= MIN_BITRATE_KBPS)
            and t.download_url
        ]
        results.append({
            "id": identity(best),
            "title": best.title,
            "artist": best.artist,
            "duration_seconds": best.duration_seconds,
            "artwork_url": best.artwork_url,
            "sources": [{"name": t.source, "url": t.source_url} for t in versions],
            "download_options": [
                {"source": t.source, "bitrate_kbps": t.bitrate_kbps, "lossless": t.lossless, "url": t.download_url}
                for t in options
            ],
        })
    if query:
        results.sort(key=lambda row: relevance_score(query, row), reverse=True)
    return results


async def search_tracks_with_status(query: str) -> dict:
    query = query.strip()
    if not query:
        return {"results": [], "providers": []}

    async def run_provider(name, provider, configured):
        if not configured:
            return name, [], {"name": name, "status": "needs_credentials"}
        try:
            tracks = await asyncio.wait_for(provider(query), timeout=PROVIDER_TIMEOUT_SECONDS)
            return name, tracks, {"name": name, "status": "ok" if tracks else "no_results"}
        except asyncio.TimeoutError:
            return name, [], {"name": name, "status": "timeout"}
        except Exception:
            return name, [], {"name": name, "status": "unavailable"}

    responses = await asyncio.gather(
        *(run_provider(name, provider, configured) for name, provider, configured in PROVIDERS)
    )
    groups = [tracks for _, tracks, _ in responses if tracks]
    return {"results": merge_tracks(groups, query=query), "providers": [status for _, _, status in responses]}


async def search_tracks(query: str) -> list[dict]:
    """Compatibility helper used by bot callers and existing integrations."""
    payload = await search_tracks_with_status(query)
    return payload["results"]
