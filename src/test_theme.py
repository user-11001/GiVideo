# -*- coding: utf-8 -*-
"""Тест переключения темы: движок всегда clam (меняется только палитра
THEME_LIGHT/THEME_DARK), цвета применяются, и ГЛАВНОЕ — геометрия виджетов
одинакова во всех состояниях (светлая -> тёмная -> светлая): элементы не
двигаются при переключении."""

import os
import sys
from tkinter import ttk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import app  # noqa: E402

failures = []

WIDGETS = ("url_entry", "quality_cb", "cookies_cb", "mode_cb", "folder_entry",
           "progress", "progress_label", "status_label", "btn_download",
           "btn_continue", "proxy_eye_btn", "playlist_check",
           "proxy_find_check")


def snap(a, root):
    root.update()  # применяет отложенную компоновку
    return [(w.winfo_x(), w.winfo_y(), w.winfo_width(), w.winfo_height())
            for w in (getattr(a, n) for n in WIDGETS)]


def diff(p0, p1):
    return [(n, b, d) for n, b, d in zip(WIDGETS, p0, p1) if b != d]


def hook(root, a):
    # 1) старт: светлая палитра, движок clam
    if a.dark_var.get() is not False:
        failures.append("по умолчанию dark_var не False")
    if str(ttk.Style(root).theme_use()) != "clam":
        failures.append("старт: theme=%r, ожидался clam"
                        % ttk.Style(root).theme_use())
    if root.cget("bg") != app.THEME_LIGHT["bg"]:
        failures.append("старт: bg=%r" % root.cget("bg"))
    if a.progress_label.cget("fg") != app.THEME_LIGHT["muted"]:
        failures.append("старт: progress fg=%r" % a.progress_label.cget("fg"))
    p0 = snap(a, root)

    # 2) тёмная тема
    a.dark_var.set(True)
    a._apply_theme(True)
    if str(ttk.Style(root).theme_use()) != "clam":
        failures.append("dark: theme != clam")
    if root.cget("bg") != app.THEME_DARK["bg"]:
        failures.append("dark: bg=%r" % root.cget("bg"))
    if a.progress_label.cget("fg") != app.THEME_DARK["muted"]:
        failures.append("dark: progress fg=%r" % a.progress_label.cget("fg"))
    if a.status_label.cget("bg") != app.THEME_DARK["bg"]:
        failures.append("dark: status bg=%r" % a.status_label.cget("bg"))
    p1 = snap(a, root)
    if p1 != p0:
        failures.append("dark: геометрия изменилась: %s" % diff(p0, p1))

    # 3) светлая обратно
    a.dark_var.set(False)
    a._apply_theme(False)
    if root.cget("bg") != app.THEME_LIGHT["bg"]:
        failures.append("light: bg=%r" % root.cget("bg"))
    if a.progress_label.cget("fg") != app.THEME_LIGHT["muted"]:
        failures.append("light: progress fg=%r" % a.progress_label.cget("fg"))
    if a.status_label.cget("fg") != app.THEME_LIGHT["status"]:
        failures.append("light: status fg=%r" % a.status_label.cget("fg"))
    p2 = snap(a, root)
    if p2 != p0:
        failures.append("light: геометрия изменилась: %s" % diff(p0, p2))

    # 4) повторное включение
    a._apply_theme(True)
    if str(ttk.Style(root).theme_use()) != "clam":
        failures.append("dark again: theme != clam")
    if root.cget("bg") != app.THEME_DARK["bg"]:
        failures.append("dark again: bg=%r" % root.cget("bg"))


app.run_gui(test_hook=hook)

if failures:
    print("THEME TEST FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("THEME TEST PASSED")
