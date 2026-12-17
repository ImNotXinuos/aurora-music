from app.providers.uncommon_ear import _eligible


def _track(**overrides):
    row = {
        "kind": "music",
        "license": {
            "id": "cc0",
            "status": "verified",
            "url": "https://creativecommons.org/publicdomain/zero/1.0/",
        },
        "terms": {
            "commercial": True,
            "share_alike": False,
        },
        "original_url": "https://media.example.org/track.mp3",
    }
    row.update(overrides)
    return row


def test_uncommon_ear_accepts_verified_commercial_cc0_original():
    assert _eligible(_track()) is True


def test_uncommon_ear_rejects_non_cc0_license():
    assert _eligible(_track(license={"id": "cc-by-4.0", "status": "verified"})) is False


def test_uncommon_ear_rejects_unverified_license():
    assert _eligible(_track(license={"id": "cc0", "status": "listed"})) is False


def test_uncommon_ear_rejects_noncommercial_track():
    assert _eligible(_track(terms={"commercial": False, "share_alike": False})) is False


def test_uncommon_ear_rejects_share_alike_track():
    assert _eligible(_track(terms={"commercial": True, "share_alike": True})) is False


def test_uncommon_ear_rejects_non_music_results():
    assert _eligible(_track(kind="sfx")) is False


def test_uncommon_ear_rejects_missing_or_unsafe_original_url():
    assert _eligible(_track(original_url=None)) is False
    assert _eligible(_track(original_url="http://media.example.org/track.mp3")) is False
