import asyncio

from app.providers.base import Track
from app.search import merge_tracks, search_tracks_with_status


def test_merges_same_track_and_filters_low_quality_downloads():
    rows = merge_tracks([[
        Track("Night Drive", "Artist", source="YouTube", source_url="https://example.com/a"),
        Track("Night Drive", "Artist", source="Open audio", source_url="https://example.com/b",
              bitrate_kbps=320, downloadable=True, download_url="https://example.com/file"),
    ], [
        Track("Night Drive", "Artist", source="Low quality", bitrate_kbps=128,
              downloadable=True, download_url="https://example.com/low")
    ]])
    assert len(rows) == 1
    assert len(rows[0]["sources"]) == 3
    assert len(rows[0]["download_options"]) == 1
    assert rows[0]["download_options"][0]["bitrate_kbps"] == 320


def test_empty_query_returns_empty_payload():
    result = asyncio.run(search_tracks_with_status("  "))
    assert result == {"results": [], "providers": []}


def test_download_options_require_high_quality_and_url():
    rows = merge_tracks([[
        Track("A", "B", source="no url", bitrate_kbps=320, downloadable=True),
        Track("C", "D", source="lossless", lossless=True, downloadable=True,
              download_url="https://example.com/lossless"),
    ]])
    assert len(rows[0]["download_options"]) == 0
    assert len(rows[1]["download_options"]) == 1
    assert rows[1]["download_options"][0]["lossless"] is True
