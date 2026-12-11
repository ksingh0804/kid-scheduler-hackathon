from bay_area_kids_events.events import (
    EVENTS,
    filter_events,
    format_event_blurb,
    get_event,
    list_events,
    rank_for_family,
)


def test_catalog_has_at_least_twelve_events():
    assert len(EVENTS) >= 12
    assert len(list_events()) == len(EVENTS)


def test_required_event_fields():
    required = {
        "id",
        "title",
        "day",
        "date_label",
        "time_window",
        "city",
        "region",
        "drive_minutes_from_brentwood",
        "age_min",
        "age_max",
        "cost",
        "category",
        "summary",
        "url",
    }
    for event in EVENTS:
        assert required.issubset(event.keys())
        assert event["age_min"] <= event["age_max"]
        assert event["region"] in {"East Bay", "SF", "North Bay", "Peninsula", "South Bay"}


def test_covers_named_venues():
    titles = " ".join(e["title"].lower() for e in EVENTS)
    for needle in (
        "brentwood farmers",
        "lindsay wildlife",
        "fairyland",
        "discovery museum",
        "oakland zoo",
        "habitot",
        "curiodyssey",
        "happy hollow",
    ):
        assert needle in titles


def test_filter_by_region_and_drive():
    east = filter_events(region="East Bay", max_drive_minutes=40)
    assert east
    assert all(e["region"] == "East Bay" for e in east)
    assert all(e["drive_minutes_from_brentwood"] <= 40 for e in east)


def test_filter_weekend_and_age():
    weekend = filter_events(weekend_only=True, age=3)
    assert weekend
    assert all(e["day"] in {"Saturday", "Sunday"} for e in weekend)
    assert all(e["age_min"] <= 3 <= e["age_max"] for e in weekend)


def test_get_event_and_blurb():
    event = get_event("brentwood-farmers-kids-zone")
    assert event is not None
    blurb = format_event_blurb(event)
    assert "Brentwood" in blurb
    assert "Saturday" in blurb


def test_rank_for_family_prefers_nearby():
    ranked = rank_for_family(region="East Bay", weekend_only=True, max_drive_minutes=60, age=4)
    assert ranked
    drives = [e["drive_minutes_from_brentwood"] for e in ranked]
    assert drives == sorted(drives)
