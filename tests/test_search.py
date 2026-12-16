from app.providers.base import Track
from app.search import merge_tracks

def test_merges_same_track_and_filters_low_quality_downloads():
    rows = merge_tracks([[Track("Night Drive", "Artist", source="YouTube", source_url="https://example.com/a"), Track("Night Drive", "Artist", source="Open audio", source_url="https://example.com/b", bitrate_kbps=320, downloadable=True, download_url="https://example.com/file")], [Track("Night Drive", "Artist", source="Low quality", bitrate_kbps=128, downloadable=True, download_url="https://example.com/low")]])
    assert len(rows) == 1
    assert len(rows[0]["sources"]) == 3
    assert len(rows[0]["download_options"]) == 1
    assert rows[0]["download_options"][0]["bitrate_kbps"] == 320
