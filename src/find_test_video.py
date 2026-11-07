# -*- coding: utf-8 -*-
"""Поиск короткого публичного видео на Rutube для интеграционного теста."""

import json
import sys
import urllib.request

UA = {"User-Agent": "Mozilla/5.0"}


def get(url):
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20))


query = sys.argv[1] if len(sys.argv) > 1 else "трейлер"
d = get("https://rutube.ru/api/search/video/?query=" + urllib.request.quote(query) + "&page=1")
for r in d.get("results", [])[:12]:
    vid = r.get("video_url") or ""
    i = vid.rstrip("/").split("/")[-1]
    if not i:
        continue
    try:
        m = get("https://rutube.ru/api/video/" + i + "/")
    except Exception:
        continue
    dur = m.get("duration") or 0
    if dur and 30 <= dur <= 300:
        print("CANDIDATE", dur, vid, (m.get("title") or "")[:60])
