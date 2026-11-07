# -*- coding: utf-8 -*-
"""Тест состояний кнопок GUI: после успешной «Найти видео» кнопка «Скачать»
должна активироваться; во время загрузки — блокироваться; после — снова."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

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


app.run_gui(test_hook=hook)

if failures:
    print("BUTTON STATES TEST FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("BUTTON STATES TEST PASSED")
