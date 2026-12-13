import unittest
from datetime import datetime, timezone

from app.bot.handlers.branches import render_power
from app.db.models import Branch


class Stage4Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.t = lambda key, **params: {
            "branch.power_on": "Світло є 🟢",
            "branch.power_generator": "Працюємо на генераторі 🟡",
            "branch.power_off": "Тимчасово не працюємо 🔴",
            "branch.power_updated": f"Оновлено: {params.get('time', '')}",
        }.get(key, key)

    def test_render_power_statuses(self) -> None:
        branch = Branch(power_status="power", power_note="Starlink є", power_updated_at=datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc))
        text = render_power(branch, self.t)
        self.assertIn("Світло є 🟢", text)
        self.assertIn("Starlink є", text)
        self.assertIn("Оновлено:", text)


if __name__ == "__main__":
    unittest.main()

