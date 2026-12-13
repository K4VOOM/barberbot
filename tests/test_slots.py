from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from app.services.slots import get_free_slots


tz = ZoneInfo("Europe/Kyiv")


def test_empty_day_all_slots():
    day = date(2027, 3, 29)
    now = datetime(2027, 3, 28, 8, 0, tzinfo=timezone.utc)
    slots = get_free_slots(
        day=day, tz=tz, work_start=time(10), work_end=time(12),
        break_start=None, break_end=None,
        busy=[], duration=timedelta(minutes=30), now=now,
    )
    assert len(slots) == 4


def test_break_excludes_crossing_slots():
    day = date(2027, 3, 29)
    now = datetime(2027, 3, 28, 0, 0, tzinfo=timezone.utc)
    slots = get_free_slots(
        day=day, tz=tz, work_start=time(10), work_end=time(14),
        break_start=time(12), break_end=time(13),
        busy=[], duration=timedelta(minutes=90), now=now,
    )
    assert all(not (slot < datetime.combine(day, time(13), tzinfo=tz).astimezone(timezone.utc)
                    and slot + timedelta(minutes=90) > datetime.combine(day, time(12), tzinfo=tz).astimezone(timezone.utc))
               for slot in slots)


def test_busy_interval_excludes_neighbors():
    day = date(2027, 3, 29)
    now = datetime(2027, 3, 28, 0, 0, tzinfo=timezone.utc)
    busy_start = datetime.combine(day, time(11), tzinfo=tz).astimezone(timezone.utc)
    slots = get_free_slots(
        day=day, tz=tz, work_start=time(10), work_end=time(13),
        break_start=None, break_end=None,
        busy=[(busy_start, busy_start + timedelta(minutes=60))],
        duration=timedelta(minutes=60), now=now,
    )
    assert busy_start not in slots
    assert busy_start - timedelta(minutes=60) in slots


def test_today_lead_time_and_past_are_removed():
    day = date(2027, 3, 29)
    now = datetime.combine(day, time(9, 30), tzinfo=tz).astimezone(timezone.utc)
    slots = get_free_slots(
        day=day, tz=tz, work_start=time(10), work_end=time(12),
        break_start=None, break_end=None,
        busy=[], duration=timedelta(minutes=30), now=now,
    )
    assert not any(slot < now + timedelta(hours=1) for slot in slots)


def test_dst_day_keeps_wall_clock_slots():
    day = date(2027, 3, 28)
    now = datetime(2027, 3, 27, 0, 0, tzinfo=timezone.utc)
    slots = get_free_slots(
        day=day, tz=tz, work_start=time(10), work_end=time(11),
        break_start=None, break_end=None,
        busy=[], duration=timedelta(minutes=30), now=now,
    )
    assert len(slots) == 2
    assert slots[0].astimezone(tz).strftime("%H:%M") == "10:00"
    assert slots[1].astimezone(tz).strftime("%H:%M") == "10:30"