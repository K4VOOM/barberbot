import unittest

from app.bot.keyboards.admin import AdminCb, AdminStatusCb, AdminPowerCb
from app.bot.states.admin import ManualBooking, PowerStatus


class AdminMasterTests(unittest.TestCase):
    def test_admin_callbacks_round_trip(self) -> None:
        callbacks = [
            AdminCb(action="bookings", id=0),
            AdminStatusCb(booking_id=42, status="done"),
            AdminPowerCb(branch_id=3, status="generator"),
        ]
        for callback in callbacks:
            parsed = type(callback).unpack(callback.pack())
            self.assertEqual(parsed.pack(), callback.pack())

    def test_manual_and_power_states_exist(self) -> None:
        for state_name in ("branch", "service", "master", "date", "time", "name", "phone"):
            self.assertTrue(hasattr(ManualBooking, state_name))
        self.assertTrue(hasattr(PowerStatus, "note"))


if __name__ == "__main__":
    unittest.main()

