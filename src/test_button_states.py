# -*- coding: utf-8 -*-
"""Тест состояний кнопок GUI: после успешной «Найти видео» кнопка «Скачать»
должна активироваться; во время загрузки — блокироваться; после — снова."""

import os
import sys
import tkinter.messagebox

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# тест вызывает _download_failed — глушим модальные диалоги,
# иначе showerror блокирует прогон, ожидая клика
tkinter.messagebox.showerror = lambda *a, **k: None

import app  # noqa: E402

OPTIONS = [
    {"label": "Лучшее доступное (как в источнике)", "fmt": "bestvideo+bestaudio/best", "height": None},
    {"label": "1080p · H.264 · .mp4", "fmt": "137+bestaudio", "height": 1080},
]

failures = []


def hook(root, a):
    st = lambda w: str(w.cget("state"))

    # 1) стартовое состояние
    if st(a.btn_download) != "disabled":
        failures.append(f"старт: Скачать={st(a.btn_download)}")
    if st(a.btn_cancel) != "disabled":
        failures.append(f"старт: Отмена={st(a.btn_cancel)}")
    if st(a.btn_clear) != "normal":
        failures.append(f"старт: Очистить={st(a.btn_clear)}")
    if st(a.btn_continue) != "disabled":
        failures.append(f"старт: Продолжить={st(a.btn_continue)}")

    # 2) успешная «Найти видео» — «Скачать» активна
    a.url_var.set("https://rutube.ru/video/xxx/")
    a._fetch_done(OPTIONS, "Тест", "1:00", False, None)
    if st(a.btn_download) != "normal":
        failures.append(f"после поиска: Скачать={st(a.btn_download)} (ГЛАВНЫЙ БАГ)")
    if st(a.btn_cancel) != "disabled":
        failures.append(f"после поиска: Отмена={st(a.btn_cancel)}")
    if str(a.quality_cb.cget("state")) != "readonly":
        failures.append(f"после поиска: качество={a.quality_cb.cget('state')}")
    if a.quality_var.get() != OPTIONS[0]["label"]:
        failures.append(f"после поиска: выбрано={a.quality_var.get()!r}")

    # 2б) переключение в режим MP3 и обратно
    a.mode_cb.set("Только звук (MP3)")
    a.on_mode_change()
    if st(a.bitrate_cb) != "readonly":
        failures.append(f"mp3-режим: битрейт={st(a.bitrate_cb)}")
    if str(a.cover_check.cget("state")) != "normal":
        failures.append(f"mp3-режим: обложка={st(a.cover_check)}")
    if st(a.quality_cb) != "disabled":
        failures.append(f"mp3-режим: качество={st(a.quality_cb)} (должно гаснуть)")
    a.mode_cb.set("Видео (как есть)")
    a.on_mode_change()
    if st(a.bitrate_cb) != "disabled":
        failures.append(f"видео-режим: битрейт={st(a.bitrate_cb)}")
    if str(a.cover_check.cget("state")) != "disabled":
        failures.append(f"видео-режим: обложка={st(a.cover_check)}")
    if st(a.quality_cb) != "readonly":
        failures.append(f"видео-режим: качество={st(a.quality_cb)} (варианты есть)")

    # 3) начало загрузки — «Скачать» блокируется, «Отмена» активна
    a.set_busy(True)
    if st(a.btn_download) != "disabled":
        failures.append(f"загрузка: Скачать={st(a.btn_download)}")
    if st(a.btn_cancel) != "normal":
        failures.append(f"загрузка: Отмена={st(a.btn_cancel)}")
    if st(a.btn_fetch) != "disabled":
        failures.append(f"загрузка: Найти={st(a.btn_fetch)}")
    if st(a.btn_clear) != "disabled":
        failures.append(f"загрузка: Очистить={st(a.btn_clear)}")

    # 4) загрузка завершена — «Скачать» снова активна, «Открыть папку» доступна
    a._download_done("C:\\nonexistent\\file.mp4")
    if st(a.btn_download) != "normal":
        failures.append(f"после загрузки: Скачать={st(a.btn_download)}")
    if st(a.btn_cancel) != "disabled":
        failures.append(f"после загрузки: Отмена={st(a.btn_cancel)}")
    if st(a.btn_open) != "normal":
        failures.append(f"после загрузки: Открыть папку={st(a.btn_open)}")

    # 5) ошибка поиска — «Скачать» не активна (нет вариантов), «Найти» доступна
    a._fetch_failed(" fake error")
    if st(a.btn_download) != "disabled":
        failures.append(f"после ошибки: Скачать={st(a.btn_download)}")
    if st(a.btn_fetch) != "normal":
        failures.append(f"после ошибки: Найти={st(a.btn_fetch)}")
    if st(a.btn_continue) != "disabled":
        failures.append(f"после ошибки поиска: Продолжить={st(a.btn_continue)}")

    # 5б) ошибка ЗАГРУЗКИ — «Продолжить» активна (докачка с .part)
    a._fetch_done(OPTIONS, "Тест", "1:00", False, None)
    a.set_busy(True)
    a._download_failed("network error")
    if st(a.btn_continue) != "normal":
        failures.append(f"после ошибки загрузки: Продолжить={st(a.btn_continue)} (ГЛАВНАЯ ПРОВЕРКА)")
    if "Продолжить" not in a.status_var.get():
        failures.append(f"после ошибки загрузки: нет подсказки в статусе: {a.status_var.get()!r}")
    a._download_cancelled()
    if st(a.btn_continue) != "normal":
        failures.append(f"после отмены: Продолжить={st(a.btn_continue)}")

    # 6) Ctrl+V по keycode — работает на любой раскладке
    root.clipboard_clear()
    root.clipboard_append("https://paste.test/link")
    a.url_var.set("")
    a.url_entry.focus_set()
    root.update()
    a.url_entry.event_generate("<Control-KeyPress>", keycode=86, state=4)
    root.update()
    if a.url_var.get() != "https://paste.test/link":
        failures.append(f"Ctrl+V в поле по keycode: url_var={a.url_var.get()!r}")
    # фокус на кнопке — вставляет в поле ссылки
    a.url_var.set("")
    a.btn_fetch.focus_set()
    root.update()
    root.event_generate("<Control-KeyPress>", keycode=86, state=4)
    root.update()
    if a.url_var.get() != "https://paste.test/link":
        failures.append(f"Ctrl+V с фокусом на кнопке: url_var={a.url_var.get()!r}")
    # Ctrl+A по keycode — выделить всё (поле в фокусе, как у пользователя)
    a.url_entry.focus_set()
    root.update()
    a.url_entry.event_generate("<Control-KeyPress>", keycode=65, state=4)
    root.update()
    if not a.url_entry.selection_present():
        failures.append("Ctrl+A по keycode: ничего не выделено")

    # 7) русская раскладка: реальная форма события — keycode=0, keysym='??',
    #    char='v', в state Alt-бит (0xc). Проверяем хендлер фейковым событием
    import types

    fake = types.SimpleNamespace(keycode=0, keysym="??", state=0xc,
                                 char="v", widget=a.url_entry)
    a.url_var.set("")
    a._entry_shortcuts(fake)
    if a.url_var.get() != "https://paste.test/link":
        failures.append(f"Ctrl+V русская раскладка: url_var={a.url_var.get()!r}")
    if "Cyrillic_em" not in str(root.tk.call("event", "info", "<<Paste>>")):
        failures.append("маппинг <<Paste>> не содержит кириллическую клавишу")


app.run_gui(test_hook=hook)

if failures:
    print("BUTTON STATES TEST FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("BUTTON STATES TEST PASSED")
