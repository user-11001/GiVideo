# -*- coding: utf-8 -*-
"""E2E-тест режима MP3: скачивает только звук и конвертирует в MP3 с обложкой,
затем проверяет фактический битрейт через ffmpeg -i.

Запуск: python test_mp3.py [URL] [битрейт]
"""

import os
import shutil
import subprocess
import sys
import tempfile

# Названия роликов бывают с любыми символами (например, «｜» U+FF5C) —
# консоль Windows (cp1251) их не умеет; печатаем с заменой, чтобы тест
# не падал на выводе: сама программа тут ни при чём.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import fetch_info, find_ffmpeg, run_ydl  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ff = os.path.join(BASE, "tools", "ffmpeg.exe")
ffmpeg_path = _ff if os.path.isfile(_ff) else find_ffmpeg()

url = sys.argv[1] if len(sys.argv) > 1 else "https://rutube.ru/video/270f2afb97c5450e9dd7ea5a8803b55e/"
bitrate = sys.argv[2] if len(sys.argv) > 2 else "192"

print("ffmpeg:", ffmpeg_path)
info, _pl, clients = fetch_info(url)
print("Найдено:", info.get("title"))

out_dir = tempfile.mkdtemp(prefix="ytdl_mp3_test_")
opts = {
    "quiet": True, "no_warnings": True, "noprogress": True,
    "format": "bestaudio/best",
    "outtmpl": {"default": os.path.join(out_dir, "%(title)s.%(ext)s")},
    "ffmpeg_location": ffmpeg_path,
    "retries": 2, "socket_timeout": 30,
    "writethumbnail": True,
    "postprocessors": [
        {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": bitrate},
        {"key": "EmbedThumbnail", "already_have_thumbnail": False},
    ],
}
final_path = None
ok = False
try:
    info2, _cl = run_ydl(url, opts, download=True, clients_hint=clients)
    req = (info2.get("requested_downloads") or [{}])[0]
    final_path = req.get("filepath") or req.get("filename")
    size = os.path.getsize(final_path) if final_path and os.path.isfile(final_path) else 0
    print(f"Файл: {final_path} ({size} байт)")
    if not (final_path and final_path.lower().endswith(".mp3") and size > 0):
        print("ПРОВАЛ: файл не .mp3 или пустой")
    else:
        r = subprocess.run([ffmpeg_path, "-i", final_path], capture_output=True, text=True, errors="ignore")
        meta = (r.stderr or "")
        audio_line = next((ln for ln in meta.splitlines() if "Audio:" in ln), "")
        print("ffmpeg:", audio_line.strip())
        has_mp3 = "mp3" in audio_line
        want = f"{bitrate} kb/s"
        has_br = want in audio_line
        print(f"Кодек mp3: {has_mp3}; битрейт {want}: {has_br}")
        ok = has_mp3 and has_br
finally:
    if out_dir and os.path.isdir(out_dir):
        shutil.rmtree(out_dir, ignore_errors=True)

print("MP3 TEST", "PASSED" if ok else "FAILED")
sys.exit(0 if ok else 1)
