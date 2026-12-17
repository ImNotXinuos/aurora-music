import asyncio
import time
from copy import deepcopy
from difflib import SequenceMatcher

from app.config import settings
from app.providers.base import Track
from app.providers import audius, deezer, soundcloud, youtube, spotify

# Normal search is limited to music catalogues. Sound-effect and archive
# catalogues are deliberately excluded from the song search.
PROVIDER_TIMEOUT_SECONDS = 7
POPULARITY_MIN_SCORE = 35.0
RELEVANCE_MIN_SCORE = 3.0
SEARCH_CACHE_TTL_SECONDS = 3600
SEARCH_CACHE_MAX_ENTRIES = 128
_SEARCH_CACHE: dict[str, tuple[float, dict]] = {}
_SEARCH_INFLIGHT: dict[str, asyncio.Task] = {}
PROVIDERS = (
    ("Deezer", deezer.search, True),
    ("Spotify", spotify.search, bool(settings.spotify_client_id and settings.spotify_client_secret)),
    ("YouTube Music", youtube.search, bool(settings.youtube_api_key)),
    ("Audius", audius.search, True),
    ("SoundCloud", soundcloud.search, bool(
        settings.soundcloud_token or
        (settings.soundcloud_client_id and settings.soundcloud_client_secret)
    )),
)


def normalize(value: str) -> str:
    return " ".join("".join(ch if ch.isalnum() else " " for ch in value.casefold()).split())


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
    """Rank exact song and artist matches ahead of loose catalogue matches."""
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
        options = [t for t in versions if t.downloadable and t.download_url]
        popularity_values = [float(t.popularity_score) for t in versions if t.popularity_score is not None]
        provider_count = len({t.source.casefold() for t in versions if t.source})
        # Cross-catalogue confirmation is a small boost, never a substitute
        # for a real popularity metric from a provider.
        popularity = min(100.0, max(popularity_values, default=0.0) + max(0, provider_count - 1) * 2.5)
        results.append({
            "id": identity(best),
            "title": best.title,
            "artist": best.artist,
            "duration_seconds": best.duration_seconds,
            "artwork_url": best.artwork_url,
            "popularity_score": round(popularity, 1),
            "sources": [{"name": t.source, "url": t.source_url} for t in versions],
            "download_options": [
                {"source": t.source, "bitrate_kbps": t.bitrate_kbps, "lossless": t.lossless, "url": t.download_url}
                for t in options
            ],
        })
    if query:
        results.sort(
            key=lambda row: (
                -(relevance_score(query, row) * 2.0 + row.get("popularity_score", 0.0) / 20.0),
                -row.get("popularity_score", 0.0),
                normalize(row.get("title", "")),
                normalize(row.get("artist", "")),
            )
        )
    return results


async def _perform_search(query: str, cache_key: str) -> dict:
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
    merged = merge_tracks(groups, query=query)
    # A result must be relevant, demonstrably popular, and have a
    # source-authorized downloadable file.
    results = [
        row for row in merged
        if row.get("download_options")
        and row.get("popularity_score", 0.0) >= POPULARITY_MIN_SCORE
        and relevance_score(query, row) >= RELEVANCE_MIN_SCORE
    ]
    payload = {
        "results": results,
        "providers": [status for _, _, status in responses],
    }
    if len(_SEARCH_CACHE) >= SEARCH_CACHE_MAX_ENTRIES:
        oldest_key = min(_SEARCH_CACHE, key=lambda key: _SEARCH_CACHE[key][0])
        _SEARCH_CACHE.pop(oldest_key, None)
    _SEARCH_CACHE[cache_key] = (time.monotonic(), deepcopy(payload))
    return payload


async def search_tracks_with_status(query: str) -> dict:
    query = query.strip()
    if not query:
        return {"results": [], "providers": []}
    cache_key = normalize(query)
    now = time.monotonic()
    cached = _SEARCH_CACHE.get(cache_key)
    if cached and now - cached[0] < SEARCH_CACHE_TTL_SECONDS:
        return deepcopy(cached[1])
    if cached:
        _SEARCH_CACHE.pop(cache_key, None)
    task = _SEARCH_INFLIGHT.get(cache_key)
    if task is None:
        task = asyncio.create_task(_perform_search(query, cache_key))
        _SEARCH_INFLIGHT[cache_key] = task
    try:
        return deepcopy(await asyncio.shield(task))
    finally:
        if task.done() and _SEARCH_INFLIGHT.get(cache_key) is task:
            _SEARCH_INFLIGHT.pop(cache_key, None)


async def search_tracks(query: str) -> list[dict]:
    """Compatibility helper used by the Telegram bot: return only popular song rows."""
    payload = await search_tracks_with_status(query)
    return payload["results"]
