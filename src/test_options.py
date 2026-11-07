# -*- coding: utf-8 -*-
"""Быстрый тест build_quality_options на синтетических данных."""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
from app import build_quality_options, _predict_container  # noqa: E402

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

for o in build_quality_options(info):
    print(o["label"], "=>", o["fmt"])

print("predict mp4+m4a:", _predict_container("mp4", "m4a"))
print("predict webm+webm:", _predict_container("webm", "webm"))
print("predict mp4+webm:", _predict_container("mp4", "webm"))
print("predict webm+None:", _predict_container("webm", None))
