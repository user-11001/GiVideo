# -*- coding: utf-8 -*-
"""Тест плейлистов: универсальные варианты качества, состояния чекбокса,
запрет фрагмента в режиме «весь плейлист», переименование по настоящему
названию."""
import os
import shutil
import sys
import tempfile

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

# 1б) переименование по настоящему названию (плоский список дал только id)
d = tempfile.mkdtemp(prefix="pl_rename_test_")
try:
    src = os.path.join(d, "01 - g6Y9Zc1xK9Q.mp4")
    open(src, "wb").write(b"x")
    out = app._rename_with_index(d, src, "01 - ", "Настоящее название видео")
    if os.path.basename(out) != "01 - Настоящее название видео.mp4":
        failures.append(f"rename: {out!r}")
    if not os.path.isfile(out) or os.path.isfile(src):
        failures.append("rename: старый файл не переименован")
    # конфликт имён → « (1)»
    src2 = os.path.join(d, "02 - g6Y9Zc1xK9Q.mp4")
    open(src2, "wb").write(b"y")
    open(os.path.join(d, "02 - Настоящее название.mp4"), "wb").write(b"z")
    out2 = app._rename_with_index(d, src2, "02 - ", "Настоящее название")
    if os.path.basename(out2) != "02 - Настоящее название (1).mp4":
        failures.append(f"rename конфликт: {out2!r}")
    # уже правильное имя — без изменений
    src3 = os.path.join(d, "03 - Настоящее название.mp4")
    open(src3, "wb").write(b"w")
    out3 = app._rename_with_index(d, src3, "03 - ", "Настоящее название")
    if out3 != src3:
        failures.append(f"rename без изменений: {out3!r}")
finally:
    shutil.rmtree(d, ignore_errors=True)

# 1в) папка плейлиста: новая, конфликт → «-2», докачка → та же
d = tempfile.mkdtemp(prefix="pl_dir_test_")
try:
    target = os.path.join(d, "Мой плейлист")
    if app._playlist_target_dir(d, {"title": "Мой плейлист"}, False, None) != target:
        failures.append("target_dir: свежая — не совпала")
    os.makedirs(target, exist_ok=True)
    got = app._playlist_target_dir(d, {"title": "Мой плейлист"}, False, None)
    if got != target + "-2":
        failures.append(f"target_dir конфликт: {got!r} != {target + '-2'!r}")
    # докачка: can_continue + существующая папка → та же
    got = app._playlist_target_dir(d, {"title": "Мой плейлист"}, True, target)
    if got != target:
        failures.append(f"target_dir докачка: {got!r} != {target!r}")
    # третья копия → «-3»
    os.makedirs(target + "-2", exist_ok=True)
    got = app._playlist_target_dir(d, {"title": "Мой плейлист"}, False, None)
    if got != target + "-3":
        failures.append(f"target_dir третий: {got!r}")
    # докачка, но папка удалена — берётся свежее свободное имя
    shutil.rmtree(target, ignore_errors=True)
    got = app._playlist_target_dir(d, {"title": "Мой плейлист"}, True, target)
    if got != target:
        failures.append(f"target_dir докачка без папки: {got!r}")
finally:
    shutil.rmtree(d, ignore_errors=True)

# 2-5) GUI: чекбокс, гашение фрагмента, guard
PLAYLIST = {"title": "Мой плейлист", "entries": [
    {"url": "https://example.com/1", "title": "Первое", "id": "1"},
    {"url": "https://example.com/2", "title": "Второе", "id": "2"},
]}


def hook(root, a):
    st = lambda w: str(w.cget("state"))

    # 0) селекторы формата плейлиста
    h264 = a._playlist_format_selector(1080, "h264")
    vp9 = a._playlist_format_selector(1080, "vp9")
    anyf = a._playlist_format_selector(1080, None)
    no_h = a._playlist_format_selector(None, "h264")
    if not ("vcodec^=avc1" in h264 and "height<=1080" in h264 and "acodec^=mp4a" in h264):
        failures.append(f"h264-селектор: {h264!r}")
    if not ("vcodec^=vp09" in vp9 and "acodec^=opus" in vp9):
        failures.append(f"vp9-селектор: {vp9!r}")
    if "vcodec" in anyf or "height<=1080" not in anyf:
        failures.append(f"any-селектор: {anyf!r}")
    if "height<=" in no_h or "vcodec^=avc1" not in no_h:
        failures.append(f"h264 без высоты: {no_h!r}")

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
    # комбобокс формата: активен только при включённой галочке плейлиста
    if st(a.playlist_codec_cb) != "disabled":
        failures.append(f"до галочки: формат-комбобокс={st(a.playlist_codec_cb)}")

    # галочка «весь плейлист» — поля фрагмента гаснут, формат активен
    a.playlist_var.set(True)
    a._playlist_toggled()
    if str(a.frag_start_entry.cget("state")) != "disabled":
        failures.append("плейлист: поле «с» не погашено")
    if str(a.playlist_codec_cb.cget("state")) != "readonly":
        failures.append("плейлист: формат-комбобокс не активен")

    # MP3-режим — выбор формата плейлиста гаснет (кодек не важен)
    a.mode_var.set("Только звук (MP3)")
    a.on_mode_change()
    if str(a.playlist_codec_cb.cget("state")) != "disabled":
        failures.append("mp3: формат-комбобокс активен")
    a.mode_var.set("Видео (как есть)")
    a.on_mode_change()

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
