import asyncio
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from app.db.models import Booking, Branch, Master, MasterService, Schedule, Service, User
from app.services.booking import create_booking
from app.services.errors import SlotTakenError


@pytest.mark.asyncio
async def test_concurrent_identical_and_overlapping_bookings(test_sessionmaker):
    async_session = test_sessionmaker

    tz = ZoneInfo("Europe/Kyiv")
    day = date(2027, 3, 29)
    start = datetime.combine(day, time(10), tzinfo=tz).astimezone(ZoneInfo("UTC"))

    async with async_session() as setup:
        branch = Branch(name="Booking Test Branch", address="test", work_hours_text="10-20")
        setup.add(branch)
        await setup.flush()

        user = User(telegram_id=99105001, name="Booking Test", phone="+380000000000", language="uk")
        setup.add(user)
        await setup.flush()

        master = Master(name="Booking Test Master", specialization="test", branch_id=branch.id)
        service60 = Service(category="Test", name_uk="Concurrency 60", name_en="Concurrency 60", price=500, duration_min=60)
        setup.add_all([master, service60])
        await setup.flush()
        setup.add(MasterService(master_id=master.id, service_id=service60.id))
        setup.add(Schedule(master_id=master.id, weekday=day.weekday(), start_time=time(10), end_time=time(20),
                           break_start=time(14), break_end=time(15)))
        await setup.commit()
        ids = (branch.id, user.id, master.id, service60.id)

    try:
        async def create_once():
            async with async_session() as session:
                try:
                    booking = await create_booking(session, ids[1], ids[2], ids[3], start)
                    await session.commit()
                    return booking
                except IntegrityError as exc:
                    await session.rollback()
                    raise SlotTakenError() from exc

        results = await asyncio.gather(create_once(), create_once(), return_exceptions=True)
        successes = [item for item in results if not isinstance(item, BaseException)]
        failures = [item for item in results if isinstance(item, SlotTakenError)]
        assert len(successes) == 1
        assert len(failures) == 1

        async with async_session() as overlap_check:
            overlap_start = start + timedelta(minutes=30)
            try:
                await create_booking(overlap_check, ids[1], ids[2], ids[3], overlap_start)
                await overlap_check.commit()
            except (IntegrityError, SlotTakenError):
                await overlap_check.rollback()
            else:
                raise AssertionError("Overlapping 60-minute booking was accepted")

    finally:
        async with async_session() as cleanup:
            await cleanup.execute(delete(Booking).where(Booking.master_id == ids[2]))
            await cleanup.execute(delete(MasterService).where(MasterService.master_id == ids[2]))
            await cleanup.execute(delete(Schedule).where(Schedule.master_id == ids[2]))
            await cleanup.execute(delete(User).where(User.id == ids[1]))
            await cleanup.execute(delete(Master).where(Master.id == ids[2]))
            await cleanup.execute(delete(Service).where(Service.id == ids[3]))
            await cleanup.execute(delete(Branch).where(Branch.id == ids[0]))
            await cleanup.commit()