from dataclasses import dataclass
from typing import Protocol

@dataclass(slots=True)
class Track:
    title: str
    artist: str
    duration_seconds: int | None = None
    artwork_url: str | None = None
    source: str = ""
    source_url: str = ""
    bitrate_kbps: int | None = None
    downloadable: bool = False
    download_url: str | None = None
    lossless: bool = False
    provider_track_id: str | None = None
    popularity_score: float | None = None

class MusicProvider(Protocol):
    name: str
    async def search(self, query: str) -> list[Track]: ...
