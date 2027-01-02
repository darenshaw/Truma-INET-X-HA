#!/usr/bin/env python3
"""Offline checks that every language says all of it.

Home Assistant falls back to English for a missing text, and shows an error in
place of one whose {placeholder} does not match, so neither is seen until
somebody using that language runs into it.

Run: ``python3 tests/test_translations.py``
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stubs  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent / "custom_components" / "truma_inetx"


def _flat(node, path="") -> dict[str, str]:
    if isinstance(node, str):
        return {path: node}
    return {k: v for key, sub in node.items() for k, v in _flat(sub, f"{path}.{key}").items()}


def _load(path: Path) -> dict[str, str]:
    return _flat(json.loads(path.read_text(encoding="utf-8")))


STRINGS = _load(ROOT / "strings.json")
LANGUAGES = {p.stem: _load(p) for p in sorted((ROOT / "translations").glob("*.json"))}


def test_the_languages_we_say_we_have() -> None:
    assert set(LANGUAGES) == {"de", "en", "fr", "nl"}, set(LANGUAGES)
    assert LANGUAGES["en"] == STRINGS


def test_nothing_is_missing_or_left_over() -> None:
    for language, texts in LANGUAGES.items():
        assert texts.keys() == STRINGS.keys(), (language, texts.keys() ^ STRINGS.keys())
        assert all(text.strip() for text in texts.values()), language


def test_placeholders_match() -> None:
    for language, texts in LANGUAGES.items():
        for key, english in STRINGS.items():
            want, got = (sorted(set(re.findall(r"{\w+}", t))) for t in (english, texts[key]))
            assert want == got, (language, key, want, got)


def test_entity_names_do_not_collide() -> None:
    for language, texts in LANGUAGES.items():
        seen: dict[tuple[str, str], str] = {}
        for key, text in texts.items():
            match = re.fullmatch(r"\.entity\.(\w+)\.(\w+)\.name", key)
            if match:
                other = seen.setdefault((match[1], text.lower()), match[2])
                assert other == match[2], (language, text, other, match[2])


def test_the_phone_alerts_speak_them_too() -> None:
    stubs.install_homeassistant()
    stubs.load("const")
    for name in ("offline_alert", "tank_alert"):
        texts = stubs.load(name)._TEXTS
        assert texts.keys() == LANGUAGES.keys(), name
        for language, messages in texts.items():
            assert messages.keys() == texts["en"].keys(), (name, language)
            for key, text in messages.items():
                fields = [sorted(re.findall(r"{\w+}", t)) for t in (text, texts["en"][key])]
                assert fields[0] == fields[1], (name, language, key)


if __name__ == "__main__":
    stubs.run_tests(globals(), "translations")
