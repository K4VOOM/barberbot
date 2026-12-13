import json
import logging
from pathlib import Path
from typing import Any


logger = logging.getLogger(__name__)
LOCALES_DIR = Path(__file__).resolve().parent.parent / "locales"


class _MissingFormatParams(dict[str, Any]):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


class Translator:
    def __init__(self) -> None:
        self.translations: dict[str, dict[str, str]] = {}
        for lang in ("uk", "en"):
            path = LOCALES_DIR / f"{lang}.json"
            with path.open(encoding="utf-8") as file:
                translations = json.load(file)
            if not isinstance(translations, dict) or not all(
                isinstance(key, str) and isinstance(value, str)
                for key, value in translations.items()
            ):
                raise ValueError(f"Locale file must contain a flat string mapping: {path}")
            self.translations[lang] = translations

    def t(self, lang: str, key: str, **params: Any) -> str:
        requested_lang = lang if lang in self.translations else "uk"
        if requested_lang != lang:
            logger.warning("Unsupported language %r; falling back to Ukrainian", lang)

        text = self.translations[requested_lang].get(key)
        if text is None and requested_lang == "en":
            text = self.translations["uk"].get(key)
            if text is not None:
                logger.warning("Missing English translation for %r; using Ukrainian", key)
        elif text is None:
            text = self.translations["en"].get(key)
            if text is not None:
                logger.warning("Missing Ukrainian translation for %r; using English", key)

        if text is None:
            logger.warning("Missing translation key %r in all locales", key)
            return key

        return text.format_map(_MissingFormatParams(params))
