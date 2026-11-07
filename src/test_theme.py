# -*- coding: utf-8 -*-
"""Тест переключения тёмной/светлой темы: галочка по умолчанию выключена,
при включении — стиль clam с тёмной палитрой, при выключении — возврат
к системной теме и исходным цветам."""

import os
import sys
from tkinter import ttk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import app  # noqa: E402

failures = []


def hook(root, a):
    # 1) по умолчанию — светлая
    if a.dark_var.get() is not False:
        failures.append(f"по умолчанию dark_var={a.dark_var.get()!r}")

    orig = a._orig_theme

    # 2) включение тёмной темы
    a.dark_var.set(True)
    a._apply_theme(True)
    if str(ttk.Style(root).theme_use()) != "clam":
        failures.append(f"dark: theme={ttk.Style(root).theme_use()!r}")
    if root.cget("bg") != app.THEME_DARK["bg"]:
        failures.append(f"dark: bg={root.cget('bg')!r}")
    if a.progress_label.cget("fg") != app.THEME_DARK["muted"]:
        failures.append(f"dark: progress fg={a.progress_label.cget('fg')!r}")
    if a.status_label.cget("bg") != app.THEME_DARK["bg"]:
        failures.append(f"dark: status bg={a.status_label.cget('bg')!r}")

    # 3) выключение — возврат к системной теме и исходным цветам
    a.dark_var.set(False)
    a._apply_theme(False)
    if str(ttk.Style(root).theme_use()) != orig:
        failures.append(f"light: theme={ttk.Style(root).theme_use()!r}")
    if root.cget("bg") != "SystemButtonFace":
        failures.append(f"light: bg={root.cget('bg')!r}")
    if a.progress_label.cget("fg") != "#555555":
        failures.append(f"light: progress fg={a.progress_label.cget('fg')!r}")
    if a.status_label.cget("fg") != "#333333":
        failures.append(f"light: status fg={a.status_label.cget('fg')!r}")

    # 4) повторное включение работает (переключение туда-обратно)
    a._apply_theme(True)
    if str(ttk.Style(root).theme_use()) != "clam":
        failures.append("dark again: theme != clam")


app.run_gui(test_hook=hook)

if failures:
    print("THEME TEST FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("THEME TEST PASSED")
