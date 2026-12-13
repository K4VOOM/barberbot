import unittest

from app.bot.keyboards.menu import MenuCb, main_menu


class LocalizationMenuTests(unittest.TestCase):
    def test_menu_callback_round_trip(self) -> None:
        callback = MenuCb(action="language")
        parsed = MenuCb.unpack(callback.pack())
        self.assertEqual(parsed.action, "language")

    def test_main_menu_contains_language_and_hot_when_requested(self) -> None:
        labels = lambda key: key
        keyboard = main_menu(labels, show_hot=True)
        callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]
        self.assertIn("menu:hot", callbacks)
        self.assertIn("menu:language", callbacks)


if __name__ == "__main__":
    unittest.main()