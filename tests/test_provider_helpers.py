from app.providers.youtube import parse_duration


def test_youtube_iso_duration_parser():
    assert parse_duration("PT3M42S") == 222
    assert parse_duration("PT1H2M3S") == 3723
    assert parse_duration("PT45S") == 45
    assert parse_duration("P0D") is None
    assert parse_duration(None) is None
    assert parse_duration("not-a-duration") is None
