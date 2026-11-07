# -*- coding: utf-8 -*-
"""Тест строки прогресса загрузки: формат «N/100 % · скачано / всего»,
сохранение итога после склейки ffmpeg и после завершения загрузки."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import app  # noqa: E402

failures = []


def hook(root, a):
    # 1) формат при известном размере: проценты + МБ + скорость + ETA
    a.set_progress(2_000_000, 100_000_000, 4_000_000, 25)
    t = a.progress_label.cget("text")
    if t != "2/100 % · 1.9 МБ / 95.4 МБ · 3.8 МБ/с · осталось 25 с":
        failures.append(f"формат: {t!r}")

    # 2) граница: 100/100 %, без скорости/ETA
    a.set_progress(100_000_000, 100_000_000, 0, None)
    t = a.progress_label.cget("text")
    if not t.startswith("100/100 %"):
        failures.append(f"100%: {t!r}")

    # 3) при склейке ffmpeg строка не очищается
    a._merge_phase()
    t = a.progress_label.cget("text")
    if not t.startswith("100/100 %"):
        failures.append(f"после merge: {t!r}")

    # 4) после завершения загрузки остаётся финальная строка
    a.progress_reset()
    a.set_progress(50_000_000, 100_000_000, None, None)
    a._download_done("C:\\nonexistent\\file.mp4")
    t = a.progress_label.cget("text")
    if not t.startswith("50/100 %"):
        failures.append(f"после done: {t!r}")

    # 5) размер неизвестен — индикатор и «Загружено X»
    a.progress_reset()
    a.set_progress(1_500_000, 0, None, None)
    t = a.progress_label.cget("text")
    if t != "Загружено 1.4 МБ":
        failures.append(f"без размера: {t!r}")


app.run_gui(test_hook=hook)

if failures:
    print("PROGRESS TEST FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("PROGRESS TEST PASSED")
