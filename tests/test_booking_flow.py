import unittest

from app.bot.handlers.booking import BookingManageCb, DatePick, ServicePick, SlotPick
from app.bot.states.booking import BookingFlow


class BookingFlowTests(unittest.TestCase):
    def test_booking_callback_round_trips(self) -> None:
        callbacks = [
            BookingManageCb(action="cancel", id=42),
            DatePick(value="2027-03-29"),
            SlotPick(value="20270329T070000Z"),
            ServicePick(id=7, value="Стрижка"),
        ]
        for callback in callbacks:
            with self.subTest(callback=callback):
                cls = type(callback)
                parsed = cls.unpack(callback.pack())
                self.assertEqual(parsed.pack(), callback.pack())

    def test_booking_states_exist(self) -> None:
        for state_name in ("branch", "service", "master", "date", "time", "confirm"):
            self.assertTrue(hasattr(BookingFlow, state_name))


if __name__ == "__main__":
    unittest.main()
