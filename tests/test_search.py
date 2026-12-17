import asyncio

from app.providers.audius import inspect_quality
from app.providers.base import Track
from app.providers.itunes import parse_rows
from app.search import merge_tracks, search_tracks_with_status


def test_itunes_catalog_parses_song_metadata():
    rows = parse_rows([{
        "kind": "song", "trackName": "Night Drive", "artistName": "Artist",
        "trackTimeMillis": 213000, "artworkUrl100": "https://example.com/cover.jpg",
        "trackViewUrl": "https://music.apple.com/song/example",
    }, {"kind": "feature-movie", "trackName": "Not music"}])
    assert len(rows) == 1
    assert rows[0].title == "Night Drive"
    assert rows[0].artist == "Artist"
    assert rows[0].duration_seconds == 213
    assert rows[0].source == "Apple Music catalog"
    assert rows[0].downloadable is False


def test_merges_same_track_and_keeps_any_original_download_bitrate():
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
    assert len(rows[0]["download_options"]) == 2
    assert {option["bitrate_kbps"] for option in rows[0]["download_options"]} == {128, 320}


def test_empty_query_returns_empty_payload():
    result = asyncio.run(search_tracks_with_status("  "))
    assert result == {"results": [], "providers": []}


def test_download_options_require_download_permission_and_url_not_minimum_bitrate():
    rows = merge_tracks([[
        Track("A", "B", source="no url", bitrate_kbps=320, downloadable=True),
        Track("C", "D", source="lossless", lossless=True, downloadable=True,
              download_url="https://example.com/lossless"),
    ]])
    assert len(rows[0]["download_options"]) == 0
    assert len(rows[1]["download_options"]) == 1
    assert rows[1]["download_options"][0]["lossless"] is True


def test_audius_quality_requires_explicit_metadata():
    assert inspect_quality({"data": {"bitrate_kbps": 320}}) == (320, False)
    assert inspect_quality({"data": {"bitrate_bps": 320000}}) == (320, False)
    assert inspect_quality({"data": {"format": "audio/flac"}}) == (None, True)
    assert inspect_quality({"data": {"bitrate_kbps": 128}}) == (128, False)
    assert inspect_quality({"data": {"size": 50000000, "format": "audio/mpeg"}}) == (None, False)


def test_bot_sort_modes_are_alphabetical():
    from app.bot import _sort_tracks

    tracks = [
        {"title": "Zebra", "artist": "Mira"},
        {"title": "Alpha", "artist": "Zed"},
        {"title": "Moon", "artist": "Ari"},
    ]
    assert [row["artist"] for row in _sort_tracks(tracks, "ignored", "artist")] == [
        "Ari", "Mira", "Zed"
    ]
    assert [row["title"] for row in _sort_tracks(tracks, "ignored", "title")] == [
        "Alpha", "Moon", "Zebra"
    ]


def test_deezer_catalog_parses_track_metadata():
    from app.providers.deezer import parse_rows

    rows = parse_rows([{
        "id": 123, "title": "Around the World", "duration": 427,
        "link": "https://www.deezer.com/track/123",
        "artist": {"name": "Daft Punk"},
        "album": {"cover_xl": "https://example.com/cover.jpg"},
    }, {"id": 0, "title": "Invalid"}])
    assert len(rows) == 1
    assert rows[0].title == "Around the World"
    assert rows[0].artist == "Daft Punk"
    assert rows[0].duration_seconds == 427
    assert rows[0].downloadable is False
    assert rows[0].source == "Deezer catalog"



def test_search_ranking_prioritizes_exact_artist_and_track_matches():
    from app.search import merge_tracks

    groups = [[
        Track("Random Song", "Other Artist", source="Apple Music catalog"),
        Track("Around the World", "Daft Punk", source="Deezer catalog"),
        Track("One More Time", "Daft Punk", source="Audius"),
    ]]
    artist_results = merge_tracks(groups, query="Daft Punk")
    assert [row["artist"] for row in artist_results[:2]] == ["Daft Punk", "Daft Punk"]

    title_results = merge_tracks(groups, query="Around the World")
    assert title_results[0]["title"] == "Around the World"


def test_search_ranking_handles_partial_artist_typo_and_case():
    from app.search import relevance_score

    exact_artist = {"title": "Song", "artist": "The Weeknd"}
    unrelated = {"title": "Weekend Drive", "artist": "Another Artist"}
    assert relevance_score("the weeknd", exact_artist) > relevance_score("the weeknd", unrelated)


def test_search_results_are_cached_for_repeat_queries(monkeypatch):
    import app.search as search_module

    calls = {"count": 0}

    async def fake_provider(query):
        calls["count"] += 1
        return [Track("Night Drive", "Artist", source="Test", popularity_score=80, downloadable=True, download_url="/api/download/audius/1")]

    monkeypatch.setattr(search_module, "PROVIDERS", (("Test", fake_provider, True),))
    search_module._SEARCH_CACHE.clear()

    first = asyncio.run(search_module.search_tracks_with_status("Night Drive"))
    second = asyncio.run(search_module.search_tracks_with_status("  night   drive "))

    assert calls["count"] == 1
    assert first == second
    second["results"].clear()
    third = asyncio.run(search_module.search_tracks_with_status("NIGHT DRIVE"))
    assert len(third["results"]) == 1


def test_simultaneous_identical_searches_share_provider_requests(monkeypatch):
    import app.search as search_module

    calls = {"count": 0}

    async def fake_provider(query):
        calls["count"] += 1
        await asyncio.sleep(0.02)
        return [Track("Night Drive", "Artist", source="Test")]

    monkeypatch.setattr(search_module, "PROVIDERS", (("Test", fake_provider, True),))
    search_module._SEARCH_CACHE.clear()
    search_module._SEARCH_INFLIGHT.clear()

    async def run():
        return await asyncio.gather(
            search_module.search_tracks_with_status("Night Drive"),
            search_module.search_tracks_with_status("night drive"),
        )

    first, second = asyncio.run(run())
    assert calls["count"] == 1
    assert first == second


def test_bot_accepts_archive_and_commons_download_routes():
    from app.bot import _best_option

    for source, url in [
        ("Internet Archive", "/api/download/archive/demo_record"),
        ("Wikimedia Commons", "/api/download/commons/12345"),
        ("Audius", "/api/download/audius/track_123"),
    ]:
        option = _best_option({"download_options": [{
            "source": source, "url": url, "bitrate_kbps": 128,
        }]})
        assert option is not None
        assert option["track_id"] == url.rsplit("/", 1)[-1]


def test_catalogue_only_tracks_are_not_selectable():
    from app.bot import _render_results

    rows = [
        {"title": "Catalogue result", "artist": "Artist", "download_options": []},
        {"title": "Playable result", "artist": "Artist", "download_options": [{
            "source": "Internet Archive", "url": "/api/download/archive/demo_record",
            "bitrate_kbps": None, "lossless": False,
        }]},
    ]
    text, keyboard, visible = _render_results("Artist", rows, 0, "relevance", False)
    assert len(visible) == 1
    assert visible[0]["title"] == "Playable result"
    assert "Catalogue result" not in text



def test_deezer_rank_becomes_popularity_score():
    from app.providers.deezer import parse_rows

    tracks = parse_rows([{
        "id": 123, "title": "Around the World", "duration": 427, "rank": 850000,
        "link": "https://www.deezer.com/track/123",
        "artist": {"name": "Daft Punk"}, "album": {},
    }])
    assert tracks[0].popularity_score == 85.0


def test_search_keeps_only_relevant_popular_downloadable_music(monkeypatch):
    import app.search as search_module

    async def fake_provider(query):
        return [
            Track("Around the World", "Daft Punk", source="Audius",
                  downloadable=True, download_url="/api/download/audius/popular",
                  popularity_score=80),
            Track("Bird Sound Effect", "Nature Archive", source="Audius",
                  downloadable=True, download_url="/api/download/audius/noise",
                  popularity_score=95),
            Track("Around the World", "Daft Punk", source="SoundCloud",
                  downloadable=True, download_url="/api/download/soundcloud/low",
                  popularity_score=10),
        ]

    monkeypatch.setattr(search_module, "PROVIDERS", (("Test music", fake_provider, True),))
    search_module._SEARCH_CACHE.clear()
    payload = asyncio.run(search_module.search_tracks_with_status("Around the World"))
    assert [row["title"] for row in payload["results"]] == ["Around the World"]
    assert payload["results"][0]["popularity_score"] >= search_module.POPULARITY_MIN_SCORE


def test_default_search_uses_music_catalogues_only():
    import app.search as search_module

    names = [name for name, _, _ in search_module.PROVIDERS]
    assert names == ["Deezer", "Spotify", "YouTube Music", "Audius", "SoundCloud"]
    assert all("Freesound" not in name and "Archive" not in name for name in names)
