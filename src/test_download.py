# -*- coding: utf-8 -*-
"""Интеграционный тест: fetch_info + build_quality_options + загрузка через
те же параметры, что использует GUI. Удаляет скачанное после проверки.

Запуск: python test_download.py <URL> [номер_варианта_качества]
"""

import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import yt_dlp  # noqa: E402
from app import build_quality_options, fetch_info, find_ffmpeg, run_ydl  # noqa: E402

url = sys.argv[1]
pick = int(sys.argv[2]) if len(sys.argv) > 2 else -1  # по умолчанию — самый простой вариант

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ff = os.path.join(BASE, "tools", "ffmpeg.exe")
ffmpeg_path = _ff if os.path.isfile(_ff) else find_ffmpeg()
print("ffmpeg:", ffmpeg_path)
info, was_playlist, clients = fetch_info(url)
print(f"Найдено: {info.get('title')} (длительность {info.get('duration')} c)")
print("Плейлист:", was_playlist, "| клиенты:", clients)

options = build_quality_options(info)
for i, o in enumerate(options):
    print(f"  [{i}] {o['label']}  fmt={o['fmt'][:70]}")

opt = options[pick]
print("Выбран:", opt["label"])

out_dir = tempfile.mkdtemp(prefix="ytdl_test_")
opts = {
    "quiet": True, "no_warnings": True, "noprogress": True,
    "format": opt["fmt"],
    "outtmpl": {"default": os.path.join(out_dir, "%(title)s.%(ext)s")},
    "ffmpeg_location": ffmpeg_path,
    "retries": 2, "socket_timeout": 30,
}
final_path = None
try:
    info, _cl = run_ydl(url, opts, download=True, clients_hint=clients)
    req = (info.get("requested_downloads") or [{}])[0]
    final_path = req.get("filepath") or req.get("filename")
    size = os.path.getsize(final_path) if final_path and os.path.isfile(final_path) else 0
    print(f"Скачано: {final_path} ({size} байт)")
    ok = size > 0
finally:
    if out_dir and os.path.isdir(out_dir):
        shutil.rmtree(out_dir, ignore_errors=True)

print("TEST", "PASSED" if ok else "FAILED")
sys.exit(0 if ok else 1)
