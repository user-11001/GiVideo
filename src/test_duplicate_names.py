# -*- coding: utf-8 -*-
"""Тест уникальных имён файлов: « (1)», « (2)» при конфликте, санитизация
названий роликов, случай с заранее неизвестным расширением."""

import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import app  # noqa: E402

failures = []

# --- _safe_filename
for src, want in [
    ("Видео: привет/мир?", "Видео_ привет_мир_"),
    ("точка...", "точка"),
    ("  пробелы  ", "пробелы"),
    ("", "video"),
    ("CON", "_CON"),
    ("a" * 300, "a" * 180),
]:
    got = app._safe_filename(src)
    if got != want:
        failures.append(f"_safe_filename({src[:24]!r}): {got!r} != {want!r}")

# --- _unique_base
d = tempfile.mkdtemp(prefix="dupnames_test_")
try:
    if app._unique_base(d, "Видео", "mp4") != "Видео":
        failures.append("пустая папка: база изменилась")

    open(os.path.join(d, "Видео.mp4"), "wb").close()
    if app._unique_base(d, "Видео", "mp4") != "Видео (1)":
        failures.append("один конфликт: нет « (1)»")

    open(os.path.join(d, "Видео (1).mp4"), "wb").close()
    if app._unique_base(d, "Видео", "mp4") != "Видео (2)":
        failures.append("два конфликта: нет « (2)»")

    if app._unique_base(d, "Видео", "webm") != "Видео":
        failures.append("занят mp4, просим webm: зря перенумеровали")

    if app._unique_base(d, "Видео", None) != "Видео (2)":
        failures.append("ext=None: конфликт по любому расширению не найден")

    if app._unique_base(d, "Другое", "mp4") != "Другое":
        failures.append("другое имя: ложно перенумеровано")

    open(os.path.join(d, "другое.MP4"), "wb").close()
    if app._unique_base(d, "Другое", "mp4") != "Другое (1)":
        failures.append("регистр Windows: конфликт не найден")

    if app._unique_base(d, "Другое (3)", "mp4") != "Другое (3)":
        failures.append("свободный номер: зря перенумеровано")
finally:
    shutil.rmtree(d, ignore_errors=True)

if failures:
    print("DUPLICATE NAMES TEST FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("DUPLICATE NAMES TEST PASSED")
