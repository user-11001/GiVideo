# -*- coding: utf-8 -*-
"""Тест поддержки Instagram: экстракторы yt-dlp распознают ссылки Reels/постов/
Stories, а error_hint даёт правильные подсказки для ошибок Instagram."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import app  # noqa: E402
from yt_dlp.extractor.instagram import InstagramIE, InstagramStoryIE  # noqa: E402

failures = []

REEL_URLS = [
    "https://www.instagram.com/reel/DVrMKVVAaBi/",
    "https://www.instagram.com/reel/DVrMKVVAaBi",            # без слэша
    "https://instagram.com/reels/ABCdef123_-/",              # без www, множественное
    "https://www.instagram.com/p/Cx7zX4pJQ6A/?igsh=abc123",  # пост с трекингом
    "https://www.instagram.com/tv/XYZabc123/",
]
for url in REEL_URLS:
    if not InstagramIE._match_valid_url(url):
        failures.append(f"InstagramIE не распознал: {url}")

STORY_URLS = [
    "https://www.instagram.com/stories/someuser/3570766765028588805/",
    "https://www.instagram.com/stories/someuser",
]
for url in STORY_URLS:
    if not InstagramStoryIE._match_valid_url(url):
        failures.append(f"InstagramStoryIE не распознал: {url}")

# --- подсказки об ошибках Instagram
hints = [
    # рейт-лимит анонимного доступа
    ("ERROR: [instagram] DVrMKVVAaBi: The webpage request was redirected to the login page. "
     "You have exceeded the rate-limit for accessing posts anonymously",
     ["ограничил", "Cookies браузера"]),
    # Stories требуют входа
    ("ERROR: [instagram:story] someuser: You need to log in to access this content. "
     "Use --cookies-from-browser or --cookies for the authentication",
     ["Instagram", "Cookies браузера"]),
    # закрытый/ограниченный контент
    ("ERROR: [instagram] abc: Restricted Video: this post is restricted. "
     "Use --cookies-from-browser or --cookies for the authentication",
     ["Instagram", "Cookies браузера"]),
    # пустой ответ (контент недоступен анонимно)
    ("ERROR: [instagram] abc: Instagram sent an empty media response. "
     "Check if this post is accessible in your browser without being logged-in",
     ["Instagram", "Cookies браузера"]),
]
for msg, must in hints:
    hint = app.error_hint(msg)
    for word in must:
        if word not in hint:
            failures.append(f"error_hint({msg[:48]!r}…): нет {word!r} в {hint[:90]!r}")

# ошибка другого сайта не должна задевать instagram-ветку
if "Instagram" in app.error_hint("ERROR: [youtube] x: Sign in to confirm you're not a bot"):
    failures.append("ошибка YouTube попала в instagram-ветку")

# embed-фолбэк: не-instagram ссылка сразу даёт None (без сети)
if app._instagram_embed_info("https://vk.com/video-123_456") is not None:
    failures.append("_instagram_embed_info сработала на не-Instagram ссылке")
if app._instagram_embed_info("https://www.instagram.com/stories/user/123/") is not None:
    failures.append("_instagram_embed_info не должна обрабатывать Stories (нет embed)")

if failures:
    print("INSTAGRAM TEST FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("INSTAGRAM TEST PASSED")
