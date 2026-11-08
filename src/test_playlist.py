# -*- coding: utf-8 -*-
"""Тест плейлистов: универсальные варианты качества, состояния чекбокса,
запрет фрагмента в режиме «весь плейлист»."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tkinter.messagebox

tkinter.messagebox.showerror = lambda *a, **k: None  # без модальных диалогов

import app  # noqa: E402

failures = []

# 1) универсальные варианты качества (без format_id)
info = {"title": "t", "duration": 600, "formats": [
    {"format_id": "hevc-1080", "vcodec": "hevc", "acodec": "none", "ext": "mp4",
     "height": 1080, "protocol": "https"},
    {"format_id": "136", "vcodec": "avc1.4d401f", "acodec": "none", "ext": "mp4",
     "height": 720, "protocol": "https"},
]}
opts = app._generic_quality_options(info)
labels = [o["label"] for o in opts]
if labels != ["Лучшее доступное", "До 1080p", "До 720p"]:
    failures.append(f"_generic_quality_options labels: {labels!r}")
for o in opts:
    if "hevc-1080" in o["fmt"] or "136+" in o["fmt"] or o["fmt"].startswith("136"):
        failures.append(f"универсальный fmt содержит format_id: {o['fmt']!r}")
    if o.get("container") is not None:
        failures.append("универсальный вариант должен иметь container=None")

# 2-5) GUI: чекбокс, гашение фрагмента, guard
PLAYLIST = {"title": "Мой плейлист", "entries": [
    {"url": "https://example.com/1", "title": "Первое", "id": "1"},
    {"url": "https://example.com/2", "title": "Второе", "id": "2"},
]}


def hook(root, a):
    st = lambda w: str(w.cget("state"))

    # чекбокс disabled при старте
    if st(a.playlist_check) != "disabled":
        failures.append(f"старт: плейлист-чекбокс={st(a.playlist_check)}")

    # _fetch_done с плейлистом: чекбокс активен, текст с числом видео
    a._fetch_done([{"label": "Лучшее доступное", "fmt": "bestvideo+bestaudio/best",
                    "height": None, "container": None}],
                  "Первое", "3:00", None, None, PLAYLIST)
    if st(a.playlist_check) != "normal":
        failures.append(f"плейлист: чекбокс={st(a.playlist_check)}")
    if "(2 видео)" not in a.playlist_check.cget("text"):
        failures.append(f"плейлист: текст={a.playlist_check.cget('text')!r}")
    if "плейлист" not in a.status_var.get().lower():
        failures.append(f"плейлист: статус={a.status_var.get()!r}")

    # галочка «весь плейлист» — поля фрагмента гаснут
    a.playlist_var.set(True)
    a._playlist_toggled()
    if str(a.frag_start_entry.cget("state")) != "disabled":
        failures.append("плейлист: поле «с» не погашено")

    # guard: скачать плейлист с фрагментом нельзя
    a.frag_start_var.set("0:10")
    a.url_var.set("https://example.com/pl")
    a.start_download()
    if "Фрагмент" not in a.status_var.get():
        failures.append(f"guard фрагмента: статус={a.status_var.get()!r}")
    if a.busy:
        failures.append("guard фрагмента: загрузка не должна была запуститься")

    # одиночный режим — поля возвращаются
    a.playlist_var.set(False)
    a._playlist_toggled()
    if str(a.frag_start_entry.cget("state")) != "normal":
        failures.append("одиночный: поле «с» не вернулось")

    # ошибка поиска — чекбокс гаснет
    a._fetch_failed("err")
    if st(a.playlist_check) != "disabled":
        failures.append("ошибка поиска: чекбокс не погашен")


app.run_gui(test_hook=hook)

if failures:
    print("PLAYLIST TEST FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("PLAYLIST TEST PASSED")
