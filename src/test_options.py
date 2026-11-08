# -*- coding: utf-8 -*-
"""Быстрый тест build_quality_options на синтетических данных."""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
from app import build_quality_options, _predict_container, _codec_family  # noqa: E402

failures = []

# --- классификация H.265: все варианты написания vcodec
for vc, want in [
    ("hevc", "H.265"),
    ("hvc1", "H.265"),
    ("hev1", "H.265"),
    ("h265", "H.265"),      # так называет HEVC экстрактор TikTok
    ("h265.main", "H.265"),
]:
    got = _codec_family(vc)
    if got != want:
        failures.append(f"_codec_family({vc!r}): {got!r} != {want!r}")

info = {
    "title": "Тестовое видео",
    "duration": 214,
    "formats": [
        # vp9 webm потоки
        {"format_id": "303", "vcodec": "vp09.00.50.08", "acodec": "none", "ext": "webm",
         "height": 1080, "fps": 60, "tbr": 3000, "protocol": "https"},
        {"format_id": "248", "vcodec": "vp09.00.40.08", "acodec": "none", "ext": "webm",
         "height": 1080, "fps": 30, "tbr": 2500, "protocol": "https"},
        # h264 mp4
        {"format_id": "137", "vcodec": "avc1.640028", "acodec": "none", "ext": "mp4",
         "height": 1080, "fps": 30, "tbr": 2600, "protocol": "https"},
        {"format_id": "136", "vcodec": "avc1.4d401f", "acodec": "none", "ext": "mp4",
         "height": 720, "fps": 30, "tbr": 1300, "protocol": "https"},
        # av1 (mp4 контейнер у YouTube)
        {"format_id": "398", "vcodec": "av01.0.05M.08", "acodec": "none", "ext": "mp4",
         "height": 720, "fps": 30, "tbr": 1500, "protocol": "https"},
        # hevc: и каноничное имя, и вариант «h265» (TikTok) — обе должны
        # подписаться как «H.265» и не плодить дублирующих строк
        {"format_id": "hevc-1080", "vcodec": "hevc", "acodec": "none", "ext": "mp4",
         "height": 1080, "fps": 30, "tbr": 2800, "protocol": "https"},
        {"format_id": "h265-720", "vcodec": "h265", "acodec": "none", "ext": "mp4",
         "height": 720, "fps": 30, "tbr": 1200, "protocol": "https"},
        # звук
        {"format_id": "251", "vcodec": "none", "acodec": "opus", "ext": "webm",
         "tbr": 160, "protocol": "https"},
        {"format_id": "140", "vcodec": "none", "acodec": "mp4a.40.2", "ext": "m4a",
         "tbr": 129, "protocol": "https"},
        # сториборд — должен отфильтроваться
        {"format_id": "sb2", "vcodec": "unknown", "acodec": "none", "ext": "mhtml",
         "height": 1080, "protocol": "mhtml"},
    ],
}

options = build_quality_options(info)
for o in options:
    print(o["label"], "=>", o["fmt"])

h265_rows = [o["label"] for o in options if "H.265" in o["label"]]
if not h265_rows:
    failures.append("нет ни одной строки с «H.265»")
if any(o["label"].endswith(". h265 · .mp4") or " · h265 ·" in o["label"]
       for o in options):
    failures.append(f"сырая подпись «h265» в списке: {h265_rows!r}")
# в синтетике лучший звук — Opus (webm-семейство), а HEVC не живёт в webm:
# по правилам yt-dlp контейнер — mkv (у реального TikTok звук m4a → mp4)
if sorted(h265_rows) != ["1080p · H.265 · .mkv", "720p · H.265 · .mkv"]:
    failures.append(f"неожиданные H.265-строки: {h265_rows!r}")

print("predict mp4+m4a:", _predict_container("mp4", "m4a"))
print("predict webm+webm:", _predict_container("webm", "webm"))
print("predict mp4+webm:", _predict_container("mp4", "webm"))
print("predict webm+None:", _predict_container("webm", None))

if failures:
    print("OPTIONS TEST FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("OPTIONS TEST PASSED")
