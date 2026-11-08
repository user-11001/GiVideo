# -*- coding: utf-8 -*-
"""Тест склейки: yt_dlp FFmpegMergerPP + наш ffmpeg.exe.

Генерирует два крошечных файла (видео mp4 и звук m4a), склеивает их тем же
постпроцессором, которым yt-dlp склеивает DASH-потоки YouTube, и проверяет
результат декодированием.
"""

import os
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FF = os.path.join(BASE, "tools", "ffmpeg.exe")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import yt_dlp  # noqa: E402
from yt_dlp.postprocessor.ffmpeg import FFmpegMergerPP  # noqa: E402

tmp = os.path.join(os.environ["TEMP"], "ytdl_merge_test")
os.makedirs(tmp, exist_ok=True)
vpath = os.path.join(tmp, "v.mp4")
apath = os.path.join(tmp, "a.m4a")
outpath = os.path.join(tmp, "merged.mp4")
if os.path.exists(outpath):  # постпроцессор не перезаписывает готовый файл
    os.remove(outpath)

for src, args in [
    (vpath, ["-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=15",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an"]),
    (apath, ["-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-c:a", "aac", "-b:a", "96k"]),
]:
    if os.path.exists(src):
        os.remove(src)
    r = subprocess.run([FF, "-y", "-v", "error", *args, src], capture_output=True)
    assert r.returncode == 0, f"генерация {src} не удалась: {r.stderr.decode(errors='ignore')[:300]}"
print("сгенерированы:", os.path.getsize(vpath), "и", os.path.getsize(apath), "байт")

ydl = yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "ffmpeg_location": FF})
pp = FFmpegMergerPP(ydl)
info = {
    "filepath": outpath,
    "__files_to_merge": [vpath, apath],
    "requested_formats": [
        {"ext": "mp4", "protocol": "https", "acodec": "none", "vcodec": "avc1.640028"},
        {"ext": "m4a", "protocol": "https", "acodec": "mp4a.40.2", "vcodec": "none"},
    ],
}
pp.run(info)

size = os.path.getsize(outpath) if os.path.isfile(outpath) else 0
check = subprocess.run([FF, "-v", "error", "-i", outpath, "-f", "null", "-"], capture_output=True)
ok = size > 0 and check.returncode == 0 and not check.stderr
print(f"склейка: {outpath} ({size} байт), декодирование: rc={check.returncode}")
print("MERGE TEST", "PASSED" if ok else "FAILED")
sys.exit(0 if ok else 1)
