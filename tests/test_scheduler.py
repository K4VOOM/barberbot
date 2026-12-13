import unittest
from datetime import datetime, timedelta, timezone

from app.bot.handlers.schedule_actions import ReminderCb, ReviewCb
from app.bot.scheduler import build_scheduler


class SchedulerTests(unittest.TestCase):
    def test_callback_round_trips(self) -> None:
        callbacks = [ReminderCb(action="confirm", booking_id=42), ReviewCb(booking_id=42, rating=5)]
        for callback in callbacks:
            parsed = type(callback).unpack(callback.pack())
            self.assertEqual(parsed.pack(), callback.pack())

    def test_scheduler_jobs_registered(self) -> None:
        class DummyBot:
            pass
        scheduler = build_scheduler(DummyBot())
        names = {job.id for job in scheduler.get_jobs()}
        self.assertEqual(len(scheduler.get_jobs()), 2)


if __name__ == "__main__":
    unittest.main()

