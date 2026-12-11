"""Bay Area / East Bay catalog of family-friendly events for ages 2–8."""

from __future__ import annotations

from typing import Any

Event = dict[str, Any]

EVENTS: list[Event] = [
    {
        "id": "brentwood-farmers-kids-zone",
        "title": "Brentwood Farmers' Market Kids' Zone",
        "day": "Saturday",
        "date_label": "This Saturday",
        "time_window": "9:00 AM – 12:00 PM",
        "city": "Brentwood",
        "region": "East Bay",
        "drive_minutes_from_brentwood": 5,
        "age_min": 2,
        "age_max": 8,
        "cost": "Free",
        "category": "outdoors",
        "summary": "Storytime, face painting, and a mini petting corral right at the downtown farmers' market.",
        "url": "https://www.brentwoodca.gov/farmers-market",
    },
    {
        "id": "lindsay-wildlife-walnut-creek",
        "title": "Lindsay Wildlife Experience — Toddler Trek",
        "day": "Sunday",
        "date_label": "This Sunday",
        "time_window": "10:00 AM – 12:30 PM",
        "city": "Walnut Creek",
        "region": "East Bay",
        "drive_minutes_from_brentwood": 35,
        "age_min": 2,
        "age_max": 6,
        "cost": "$12–$18",
        "category": "museum",
        "summary": "Meet rehabbed owls and foxes, then a short nature scavenger hunt built for little legs.",
        "url": "https://lindsaywildlife.org/",
    },
    {
        "id": "childrens-fairyland-oakland",
        "title": "Children's Fairyland — Storybook Saturday",
        "day": "Saturday",
        "date_label": "This Saturday",
        "time_window": "10:00 AM – 4:00 PM",
        "city": "Oakland",
        "region": "East Bay",
        "drive_minutes_from_brentwood": 50,
        "age_min": 2,
        "age_max": 8,
        "cost": "$15",
        "category": "park",
        "summary": "Whimsical storybook sets, puppet shows, and gentle rides sized for preschoolers.",
        "url": "https://www.fairyland.org/",
    },
    {
        "id": "badm-sausalito",
        "title": "Bay Area Discovery Museum — Tot Spot Morning",
        "day": "Saturday",
        "date_label": "This Saturday",
        "time_window": "9:30 AM – 1:00 PM",
        "city": "Sausalito",
        "region": "North Bay",
        "drive_minutes_from_brentwood": 75,
        "age_min": 2,
        "age_max": 7,
        "cost": "$18–$22",
        "category": "museum",
        "summary": "Bay-facing play spaces, art studios, and outdoor climbing just for little explorers.",
        "url": "https://bayareadiscoverymuseum.org/",
    },
    {
        "id": "oakland-zoo-tots-safari",
        "title": "Oakland Zoo Tots Safari",
        "day": "Sunday",
        "date_label": "This Sunday",
        "time_window": "9:00 AM – 11:30 AM",
        "city": "Oakland",
        "region": "East Bay",
        "drive_minutes_from_brentwood": 55,
        "age_min": 2,
        "age_max": 5,
        "cost": "$20",
        "category": "zoo",
        "summary": "Early-entry stroller-friendly walk with animal keepers narrating for toddlers.",
        "url": "https://www.oaklandzoo.org/",
    },
    {
        "id": "habitot-mobile-east-bay",
        "title": "Habitot Mobile Museum — East Bay Pop-Up",
        "day": "Friday",
        "date_label": "This Friday",
        "time_window": "10:00 AM – 1:00 PM",
        "city": "Livermore",
        "region": "East Bay",
        "drive_minutes_from_brentwood": 30,
        "age_min": 2,
        "age_max": 6,
        "cost": "$8–$12",
        "category": "museum",
        "summary": "Hands-on sensory stations rolled into a community center for a half-day of open play.",
        "url": "https://www.habitot.org/",
    },
    {
        "id": "curiodyssey-san-mateo",
        "title": "CuriOdyssey — Little Scientists Lab",
        "day": "Saturday",
        "date_label": "This Saturday",
        "time_window": "10:30 AM – 12:30 PM",
        "city": "San Mateo",
        "region": "Peninsula",
        "drive_minutes_from_brentwood": 70,
        "age_min": 3,
        "age_max": 8,
        "cost": "$16",
        "category": "museum",
        "summary": "Wildlife hall plus a short science lab where kids mix colors and watch bubbles float.",
        "url": "https://curiodyssey.org/",
    },
    {
        "id": "happy-hollow-san-jose",
        "title": "Happy Hollow Park & Zoo — Puppet Parade",
        "day": "Sunday",
        "date_label": "This Sunday",
        "time_window": "11:00 AM – 3:00 PM",
        "city": "San Jose",
        "region": "South Bay",
        "drive_minutes_from_brentwood": 80,
        "age_min": 2,
        "age_max": 8,
        "cost": "$18–$25",
        "category": "zoo",
        "summary": "Mini-zoo, gentle rides, and a midday puppet parade that toddlers can follow.",
        "url": "https://happyhollow.org/",
    },
    {
        "id": "sf-childrens-creativity-museum",
        "title": "Children's Creativity Museum — Claymation Hour",
        "day": "Saturday",
        "date_label": "This Saturday",
        "time_window": "11:00 AM – 2:00 PM",
        "city": "San Francisco",
        "region": "SF",
        "drive_minutes_from_brentwood": 65,
        "age_min": 4,
        "age_max": 8,
        "cost": "$16",
        "category": "museum",
        "summary": "Make a one-minute claymation clip together, then explore the music and animation studios.",
        "url": "https://creativity.org/",
    },
    {
        "id": "berkeley-adventure-playground",
        "title": "Berkeley Adventure Playground — Tool Time",
        "day": "Sunday",
        "date_label": "This Sunday",
        "time_window": "11:00 AM – 3:00 PM",
        "city": "Berkeley",
        "region": "East Bay",
        "drive_minutes_from_brentwood": 55,
        "age_min": 3,
        "age_max": 8,
        "cost": "Donation",
        "category": "outdoors",
        "summary": "Kids hammer, paint, and climb on a waterfront playground designed for creative construction.",
        "url": "https://www.cityofberkeley.info/Adventure_Playground/",
    },
    {
        "id": "blackhawk-museum-kids-day",
        "title": "Blackhawk Museum — Little Drivers Day",
        "day": "Saturday",
        "date_label": "This Saturday",
        "time_window": "10:00 AM – 1:00 PM",
        "city": "Danville",
        "region": "East Bay",
        "drive_minutes_from_brentwood": 25,
        "age_min": 2,
        "age_max": 7,
        "cost": "$10–$15",
        "category": "museum",
        "summary": "Kid-height car exhibits, sticker scavenger hunts, and a quiet story corner for resets.",
        "url": "https://www.blackhawkmuseum.org/",
    },
    {
        "id": "livermore-library-storytime",
        "title": "Livermore Public Library — Music & Movement",
        "day": "Tuesday",
        "date_label": "Next Tuesday",
        "time_window": "10:15 AM – 11:00 AM",
        "city": "Livermore",
        "region": "East Bay",
        "drive_minutes_from_brentwood": 28,
        "age_min": 2,
        "age_max": 5,
        "cost": "Free",
        "category": "storytime",
        "summary": "Songs, scarves, and picture books — perfect midweek outing with an easy nap window after.",
        "url": "https://www.livermorelibrary.net/",
    },
    {
        "id": "sf-zoo-toddler-tuesdays",
        "title": "San Francisco Zoo — Toddler Tuesdays",
        "day": "Tuesday",
        "date_label": "Next Tuesday",
        "time_window": "9:30 AM – 12:00 PM",
        "city": "San Francisco",
        "region": "SF",
        "drive_minutes_from_brentwood": 70,
        "age_min": 2,
        "age_max": 4,
        "cost": "$15–$22",
        "category": "zoo",
        "summary": "Quieter morning hours, animal meet-and-greets, and a sensory garden stop for littles.",
        "url": "https://www.sfzoo.org/",
    },
    {
        "id": "walnut-creek-open-space-story-hike",
        "title": "Walnut Creek Open Space — Story Hike",
        "day": "Sunday",
        "date_label": "This Sunday",
        "time_window": "9:30 AM – 11:00 AM",
        "city": "Walnut Creek",
        "region": "East Bay",
        "drive_minutes_from_brentwood": 35,
        "age_min": 3,
        "age_max": 8,
        "cost": "Free",
        "category": "outdoors",
        "summary": "A ranger-led half-mile hike with picture-book stops and stickers at the trailhead.",
        "url": "https://www.walnut-creek.org/",
    },
]

WEEKEND_DAYS = {"Saturday", "Sunday"}


def list_events() -> list[Event]:
    return [dict(e) for e in EVENTS]


def get_event(event_id: str) -> Event | None:
    for event in EVENTS:
        if event["id"] == event_id:
            return dict(event)
    return None


def filter_events(
    *,
    region: str | None = None,
    day: str | None = None,
    weekend_only: bool = False,
    max_drive_minutes: int | None = None,
    age: int | None = None,
    city: str | None = None,
    category: str | None = None,
) -> list[Event]:
    results: list[Event] = []
    for event in EVENTS:
        if region and event["region"].lower() != region.lower():
            continue
        if day and event["day"].lower() != day.lower():
            continue
        if weekend_only and event["day"] not in WEEKEND_DAYS:
            continue
        if max_drive_minutes is not None and event["drive_minutes_from_brentwood"] > max_drive_minutes:
            continue
        if age is not None and not (event["age_min"] <= age <= event["age_max"]):
            continue
        if city and city.lower() not in event["city"].lower():
            continue
        if category and event["category"].lower() != category.lower():
            continue
        results.append(dict(event))
    return results


def rank_for_family(
    *,
    region: str | None = "East Bay",
    weekend_only: bool = True,
    max_drive_minutes: int = 60,
    age: int = 4,
) -> list[Event]:
    """Prefer close East Bay weekend options for Maya/Leo/Sam-sized kids."""
    matched = filter_events(
        region=region,
        weekend_only=weekend_only,
        max_drive_minutes=max_drive_minutes,
        age=age,
    )
    if not matched:
        matched = filter_events(weekend_only=weekend_only, max_drive_minutes=max_drive_minutes, age=age)
    return sorted(matched, key=lambda e: (e["drive_minutes_from_brentwood"], e["title"]))


def format_event_blurb(event: Event) -> str:
    return (
        f"{event['title']} in {event['city']} on {event['day']} {event['time_window']} "
        f"(ages {event['age_min']}-{event['age_max']}, ~{event['drive_minutes_from_brentwood']} min from Brentwood)"
    )
