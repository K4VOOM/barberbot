import unittest

from app.bot.handlers.bonuses import BonusAdminCb


class BonusTests(unittest.TestCase):
    def test_bonus_admin_callback_round_trip(self) -> None:
        callback = BonusAdminCb(action="adjust", user_id=42)
        parsed = BonusAdminCb.unpack(callback.pack())
        self.assertEqual(parsed.pack(), callback.pack())


if __name__ == "__main__":
    unittest.main()

