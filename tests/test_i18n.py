import re
import unittest

from app.i18n import Translator


class TranslatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.translator = Translator()

    def test_locales_have_matching_keys_and_placeholders(self) -> None:
        uk = self.translator.translations["uk"]
        en = self.translator.translations["en"]
        self.assertEqual(uk.keys(), en.keys())
        for key in uk:
            with self.subTest(key=key):
                self.assertEqual(
                    re.findall(r"{([^{}]+)}", uk[key]),
                    re.findall(r"{([^{}]+)}", en[key]),
                )

    def test_missing_parameter_is_left_as_placeholder(self) -> None:
        self.assertEqual(self.translator.t("en", "greeting"), "Welcome, {name}!")

    def test_missing_english_translation_falls_back_to_ukrainian(self) -> None:
        self.translator.translations["en"].pop("menu.booking")
        with self.assertLogs("app.i18n", level="WARNING"):
            result = self.translator.t("en", "menu.booking")
        self.assertEqual(result, self.translator.translations["uk"]["menu.booking"])

    def test_missing_translation_returns_key(self) -> None:
        with self.assertLogs("app.i18n", level="WARNING"):
            result = self.translator.t("en", "missing.key")
        self.assertEqual(result, "missing.key")


if __name__ == "__main__":
    unittest.main()
