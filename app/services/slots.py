from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Booking, DayOff, Schedule, Service, Master, MasterService, Setting


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def get_free_slots(
    *,
    day: date,
    tz: ZoneInfo,
    work_start: time,
    work_end: time,
    break_start: time | None,
    break_end: time | None,
    busy: list[tuple[datetime, datetime]],
    duration: timedelta,
    now: datetime,
    step: timedelta = timedelta(minutes=30),
    min_lead: timedelta = timedelta(hours=1),
) -> list[datetime]:
    now_utc = _as_utc(now)
    earliest = now_utc + min_lead

    intervals: list[tuple[datetime, datetime]] = []
    start_local = datetime.combine(day, work_start, tzinfo=tz)
    end_local = datetime.combine(day, work_end, tzinfo=tz)

    if break_start is not None and break_end is not None:
        break_start_local = datetime.combine(day, break_start, tzinfo=tz)
        break_end_local = datetime.combine(day, break_end, tzinfo=tz)
        intervals.append((_as_utc(start_local), _as_utc(break_start_local)))
        intervals.append((_as_utc(break_end_local), _as_utc(end_local)))
    else:
        intervals.append((_as_utc(start_local), _as_utc(end_local)))

    busy_utc = [(_as_utc(start), _as_utc(end)) for start, end in busy]
    result: list[datetime] = []

    for interval_start, interval_end in intervals:
        candidate = interval_start
        while candidate + duration <= interval_end:
            candidate_end = candidate + duration
            if candidate >= earliest:
                overlaps = any(candidate < busy_end and candidate_end > busy_start
                               for busy_start, busy_end in busy_utc)
                if not overlaps:
                    result.append(candidate)
            candidate += step

    return sorted(set(result))


async def get_slots_for_day(
    session: AsyncSession,
    master_id: int,
    service_id: int,
    day: date,
) -> list[datetime]:
    tz = ZoneInfo("Europe/Kyiv")

    schedule_result = await session.execute(
        select(Schedule).where(Schedule.master_id == master_id,
                              Schedule.weekday == day.weekday())
    )
    schedule = schedule_result.scalar_one_or_none()
    if schedule is None:
        return []

    dayoff = await session.execute(
        select(DayOff.id).where(DayOff.master_id == master_id,
                               DayOff.date == day)
    )
    if dayoff.scalar_one_or_none() is not None:
        return []

    service = await session.get(Service, service_id)
    if service is None or not service.is_active:
        return []

    start = datetime.combine(day, time.min, tzinfo=tz).astimezone(timezone.utc)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz).astimezone(timezone.utc)

    bookings = await session.execute(
        select(Booking.starts_at, Booking.ends_at).where(
            Booking.master_id == master_id,
            Booking.status.in_(("new", "confirmed")),
            Booking.starts_at < end,
            Booking.ends_at > start,
        )
    )

    return get_free_slots(
        day=day,
        tz=tz,
        work_start=schedule.start_time,
        work_end=schedule.end_time,
        break_start=schedule.break_start,
        break_end=schedule.break_end,
        busy=list(bookings.all()),
        duration=timedelta(minutes=service.duration_min),
        now=datetime.now(timezone.utc),
    )


async def get_hot_slots(session: AsyncSession, now: datetime) -> list[tuple[int, int, datetime, int]]:
    setting = await session.get(Setting, "hot_windows_enabled")
    if setting is None or setting.value.lower() not in ("1", "true", "on", "yes"):
        return []
    tz = ZoneInfo("Europe/Kyiv")
    local_now = now.astimezone(tz) if now.tzinfo else now.replace(tzinfo=timezone.utc).astimezone(tz)
    day = local_now.date()
    upper = local_now + timedelta(hours=4)
    result = await session.execute(
        select(Master.id, MasterService.service_id)
        .join(MasterService, MasterService.master_id == Master.id)
        .where(Master.is_active == True)
        .distinct()
    )
    hot = []
    for master_id, service_id in result.all():
        for slot in await get_slots_for_day(session, master_id, service_id, day):
            local = slot.astimezone(tz)
            if local_now <= local <= upper:
                service = await session.get(Service, service_id)
                hot.append((master_id, service_id, slot, service.price if service else 0))
    return hot