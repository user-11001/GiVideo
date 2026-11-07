# -*- coding: utf-8 -*-
"""Тест автоподстановки ссылки из буфера при открытии программы.
Тест автоподстановки ссылки из буфера обмена при открытии программы."""
import os
import sys
import tkinter as tk

sys.path.insert(0, r"C:\GiVideo\src")
import app  # noqa: E402

failures = []
LINK = "https://dzen.ru/video/watch/1a2b3c4d5e6f7a8b9c0d1e2f"


def set_clip(text):
    r = tk.Tk()
    r.withdraw()
    r.clipboard_clear()
    if text is not None:
        r.clipboard_append(text)
    r.update()
    r.destroy()


def check_case(clip, want_url, want_status, label):
    set_clip(clip)
    seen = {}

    def hook(root, a):
        seen["url"] = a.url_var.get()
        seen["status"] = a.status_var.get()

    app.run_gui(test_hook=hook)
    if seen["url"] != want_url:
        failures.append(f"{label}: url={seen['url']!r}, ожидалось {want_url!r}")
    if want_status and "буфер" not in seen["status"]:
        failures.append(f"{label}: нет подсказки в статусе: {seen['status']!r}")
    if not want_status and "буфер" in seen["status"]:
        failures.append(f"{label}: лишняя подсказка: {seen['status']!r}")


# 1) в буфере ссылка — подставляется
check_case(LINK, LINK, True, "ссылка https")
check_case("www.youtube.com/watch?v=abc", "www.youtube.com/watch?v=abc", True, "ссылка www")
# 2) произвольный текст — не трогаем
check_case("просто скопированный текст", "", False, "текст")
# 3) пустой буфер — поле пустое
check_case(None, "", False, "пустой буфер")
# 4) многострочный текст, начинающийся с http — не вставляем
check_case("https://example.com\nвторая строка", "", False, "многострочный")

if failures:
    print("AUTOFILL TEST FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("AUTOFILL TEST PASSED")
