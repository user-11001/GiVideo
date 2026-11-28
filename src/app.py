# -*- coding: utf-8 -*-
"""Загрузчик видео с YouTube.

GUI на tkinter, движок загрузки — yt-dlp, склейка видео/звука — ffmpeg
(без перекодирования, качество остаётся исходным).
"""

import json
import os
import re
import shutil
import socket
import socketserver
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import urllib.parse
import urllib.request

try:
    import yt_dlp
except ImportError:
    yt_dlp = None

APP_VERSION = "5.1 beta"
APP_TITLE = f"GiVideo {APP_VERSION} - загрузка из Youtube, VK, Rutube, OK, TikTok, Дзен, insta"

# Палитра тёмной темы (светлая — системные цвета по умолчанию)
THEME_DARK = {
    "bg": "#2b2b2b",        # окно и панели
    "fg": "#e8e8e8",        # основной текст
    "muted": "#a8a8a8",     # вторичный текст (строка прогресса)
    "status": "#d0d0d0",    # строка статуса
    "field_bg": "#3a3a3a",  # поля ввода и выпадающие списки
    "field_fg": "#e8e8e8",
    "button_bg": "#3f3f46",
    "button_fg": "#e8e8e8",
    "button_active": "#4b4b54",
    "accent": "#4a9eff",    # полоса прогресса
    "trough": "#3a3a3a",
}

# Светлая палитра: те же ключи, тот же движок clam — меняются только цвета.
# Раньше светлая тема была системной («vista»), у которой другие внутренние
# отступы виджетов, поэтому при каждом переключении всё съезжало на пиксели.
THEME_LIGHT = {
    "bg": "#f0f0f0",        # окно и панели
    "fg": "#000000",        # основной текст
    "muted": "#555555",     # вторичный текст (строка прогресса)
    "status": "#333333",    # строка статуса
    "field_bg": "#ffffff",  # поля ввода и выпадающие списки
    "field_fg": "#000000",
    "button_bg": "#e1e1e1",
    "button_fg": "#000000",
    "button_active": "#c9c9c9",
    "accent": "#4a9eff",    # полоса прогресса
    "trough": "#c8c8c8",
}


def _build_ca_bundle():
    """certifi + наши дополнительные промежуточные сертификаты.

    Некоторые CDN (например, VK/okcdn.ru) не отдают промежуточные сертификаты
    в TLS-рукопожатии — Python не умеет догружать их, как это делают браузеры,
    поэтому добавляем их в бандл вручную (assets/ca_extras.pem).
    """
    try:
        import certifi
        base = certifi.where()
    except Exception:
        return None
    data = None
    try:
        data = open(base, "rb").read()
    except OSError:
        return None
    extras = os.path.join(_bundled_dir(), "assets", "ca_extras.pem")
    if os.path.isfile(extras):
        try:
            if not data.endswith(b"\n"):
                data += b"\n"
            data += open(extras, "rb").read()
        except OSError:
            pass
    out = os.path.join(os.environ.get("TEMP", _app_dir()), "YouTubeDownloader_ca.pem")
    try:
        with open(out, "wb") as f:
            f.write(data)
        return out
    except OSError:
        return base


def _install_ca_bundle():
    """Подставляет расширенный CA-бандл в yt-dlp вместо чистого certifi."""
    path = _build_ca_bundle()
    if not path:
        return
    shim = type("_CaBundle", (), {"where": staticmethod(lambda: path)})()
    for mod_name in ("yt_dlp.networking._helper", "yt_dlp.utils._legacy"):
        try:
            module = __import__(mod_name, fromlist=["certifi"])
            if hasattr(module, "certifi"):
                module.certifi = shim
        except Exception:
            pass

# ---------------------------------------------------------------- утилиты


def _app_dir():
    """Папка рядом с exe (или с .py при запуске из исходников)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def _bundled_dir():
    """Папка с ресурсами, распакованными PyInstaller (sys._MEIPASS)."""
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def find_ffmpeg():
    """Путь к ffmpeg.exe: рядом с программой, затем встроенный, затем PATH."""
    for d in (_app_dir(), _bundled_dir()):
        p = os.path.join(d, "ffmpeg.exe")
        if os.path.isfile(p):
            return p
    return "ffmpeg"


def _install_yandex_cookies():
    """Учит yt-dlp читать cookies Яндекс Браузера.

    Яндекс Браузер основан на Chromium и хранит cookies так же (Local State
    с DPAPI-ключом + AES-GCM), но yt-dlp о нём не знает. Добавляем его
    в список поддерживаемых и подставляем правильный путь к профилю.
    В свежих версиях yt-dlp поддержка может появиться сама — тогда хук не нужен."""
    try:
        from yt_dlp import cookies as _c
    except Exception:
        return
    if "yandex" in _c.SUPPORTED_BROWSERS:
        return
    orig = _c._get_chromium_based_browser_settings

    def _settings(browser_name):
        if browser_name != "yandex":
            return orig(browser_name)
        if sys.platform in ("cygwin", "win32"):
            base = os.path.expandvars(r"%LOCALAPPDATA%\Yandex\YandexBrowser\User Data")
        elif sys.platform == "darwin":
            base = os.path.expanduser("~/Library/Application Support/Yandex/YandexBrowser")
        else:
            base = os.path.join(_config_home_compat(), "yandex-browser")
        return {"browser_dir": base, "keyring_name": "Chromium", "supports_profiles": True}

    def _config_home_compat():
        return os.path.join(os.path.expanduser("~"), ".config")

    _c._get_chromium_based_browser_settings = _settings
    _c.CHROMIUM_BASED_BROWSERS.add("yandex")
    _c.SUPPORTED_BROWSERS.add("yandex")


# Расширенный CA-бандл и поддержка Яндекс Браузера — при импорте модуля.
if yt_dlp is not None:
    try:
        _install_ca_bundle()
    except Exception:
        pass
    try:
        _install_yandex_cookies()
    except Exception:
        pass


def _fmt_size(n):
    if not n:
        return "?"
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if n < 1024 or unit == "ГБ":
            return f"{n:.1f} {unit}" if unit != "Б" else f"{int(n)} {unit}"
        n /= 1024.0


def _fmt_speed(n):
    return f"{_fmt_size(n)}/с" if n else ""


def _fmt_eta(s):
    if s is None:
        return ""
    s = int(s)
    if s >= 3600:
        return f"{s // 3600} ч {(s % 3600) // 60:02d} мин"
    if s >= 60:
        return f"{s // 60} мин {s % 60:02d} с"
    return f"{s} с"


def _fmt_duration(sec):
    if not sec:
        return ""
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# ------------------------------------------------------------ форматы видео

CODEC_LABELS = [
    ("av01", "AV1"),
    ("avc", "H.264"),
    ("h265", "H.265"),
    ("hvc", "H.265"),
    ("hev", "H.265"),
    ("vp9", "VP9"),
    ("vp09", "VP9"),
    ("vp8", "VP8"),
]


def _codec_family(vcodec):
    vc = vcodec or ""
    for prefix, label in CODEC_LABELS:
        if vc.startswith(prefix):
            return label
    return vc.split(".")[0] if vc else "видео"


def _family_for(f):
    """Семейство кодека для подписи. У части форматов (прогрессивные mp4
    Vimeo) кодек не объявлен, но это H.264 — подтверждается соседними
    HLS-потоками той же высоты."""
    vc = f.get("vcodec")
    if vc:
        return _codec_family(vc)
    if (f.get("ext") or "").lower() == "mp4":
        return "H.264"
    return "видео"


def _parse_height(f):
    h = f.get("height")
    if h:
        return int(h)
    m = re.search(r"x(\d+)\s*$", f.get("resolution") or "")
    return int(m.group(1)) if m else None


def _video_formats(info):
    """Видеокандидаты; высота может быть None (форматы без метаданих, OK.ru)."""
    out = []
    for f in info.get("formats") or []:
        if f.get("vcodec") == "none":
            continue
        if f.get("vcodec") is None and f.get("acodec") not in (None, "none"):
            continue  # чистый звук без объявления кодека видео
        if f.get("ext") == "mhtml" or "mhtml" in (f.get("protocol") or ""):
            continue
        out.append((_parse_height(f), f))
    return out


def _best_audio(info):
    """Формат звука, который yt-dlp выберет как bestaudio (примерно: по bitrate)."""
    auds = [f for f in info.get("formats") or []
            if f.get("acodec") not in (None, "none") and f.get("ext") in ("m4a", "mp4", "webm", "opus", "mp3")]
    if not auds:
        return None
    auds.sort(key=lambda f: (f.get("tbr") or 0))
    return auds[-1]


def _norm_ext(e):
    # mp4/m4a/mp3 — одно семейство контейнеров (mp4-ветка yt-dlp)
    return {"m4a": "mp4", "mp3": "mp4"}.get(e, e)


def _predict_container(video_ext, audio_ext):
    """Приближение правила yt-dlp get_compatible_ext: mp4/webm при совпадении
    семей контейнеров, иначе mkv."""
    if not audio_ext:
        return video_ext
    if _norm_ext(video_ext) == _norm_ext(audio_ext):
        return _norm_ext(video_ext)
    return "mkv"


def build_quality_options(info):
    """Список вариантов качества: «Лучшее доступное» + варианты по разрешениям.

    Для каждого разрешения берём лучшую видеодорожку каждого кодека.
    Для H.264 предпочитаем звук m4a, чтобы итоговый файл был .mp4.
    Форматы без высоты (например, OK.ru: html5-video-med/high) идут
    отдельной группой с подписями «высокое/среднее качество».
    Видеопоток никогда не перекодируется — качество исходное.
    """
    best_fmt = ("bestvideo[format_id*=high]+bestaudio[format_id*=high]/"
                "bestvideo+bestaudio/best")
    options = [{
        "label": "Лучшее доступное (как в источнике)",
        "fmt": best_fmt,
        "height": None,
        "container": None,
    }]

    best_audio = _best_audio(info)
    audio_ext_default = (best_audio or {}).get("ext")

    by_height = {}
    heightless = []
    for h, f in _video_formats(info):
        if h:
            by_height.setdefault(h, []).append(f)
        else:
            heightless.append(f)

    def rank(f):
        # 1) без водяного знака (TikTok помечает такие форматы);
        # 2) прямые (https) потоки надёжнее HLS: у Vimeo HLS часто под DRM.
        #    Бонус должен перевешивать и fps (у прогрессивных форматов Vimeo
        #    fps не указан), и tbr.
        https_bonus = 100000 if f.get("protocol") == "https" else 0
        watermarked = "watermarked" in (
            (f.get("format_note") or "") + str(f.get("has_watermark") or "")).lower()
        return (1 if watermarked else 0, https_bonus,
                f.get("fps") or 0, f.get("tbr") or 0)

    # --- форматы без высоты (OK.ru и похожие): «высокое/среднее качество»
    def quality_word(f):
        """(ключ_приоритета, слово) по имени формата: fullhd/high/med/low…"""
        fid = (f.get("format_id") or "").lower()
        m = re.search(r"(fullhd|1080|max|high|hd|med|low)", fid)
        if not m:
            return 0, "Исходное"
        key = m.group(1)
        word = {"fullhd": "FullHD", "1080": "FullHD", "max": "Максимальное",
                "high": "Высокое", "hd": "HD", "med": "Среднее",
                "low": "Низкое"}.get(key, "Исходное")
        return {"fullhd": 6, "1080": 6, "max": 5, "high": 4, "hd": 3,
                "med": 2, "low": 1}.get(key, 0), word

    if heightless:
        for f in sorted(heightless, key=lambda f: (quality_word(f)[0], rank(f)),
                        reverse=True):
            fam = _family_for(f)
            fid = f["format_id"]
            # vcodec/acodec не объявлены вовсе (прогрессивные mp4 Vimeo) —
            # звук уже внутри, качаем как есть; acodec='none' — видео без
            # звука, добавляем лучший аудиопоток (предпочитая «high»)
            combined = f.get("acodec") not in (None, "none") or (
                f.get("vcodec") is None and f.get("acodec") is None)
            if combined:
                fmt = fid
                container = _predict_container(f.get("ext"), None)
            else:
                fmt = f"{fid}+bestaudio[format_id*=high]/{fid}+bestaudio/{fid}"
                container = _predict_container(f.get("ext"), audio_ext_default)
            word = quality_word(f)[1]

            options.append({
                "label": f"{word} качество · {fam} · .{container}",
                "fmt": fmt,
                "height": None,
                "container": container,
            })

    for h in sorted(by_height, reverse=True):
        fam_best = {}
        for f in by_height[h]:
            fam = _family_for(f)
            if fam not in fam_best or rank(f) > rank(fam_best[fam]):
                fam_best[fam] = f
        for f in sorted(fam_best.values(), key=rank, reverse=True):
            fam = _family_for(f)
            fid = f["format_id"]
            fps = f.get("fps")
            fps_tag = f"{int(fps)}" if fps and fps > 30 else ""

            # формат без объявления кодеков (например, прогрессивные mp4 Vimeo)
            # уже содержит звук внутри — качаем его как есть
            combined = f.get("acodec") not in (None, "none") or f.get("vcodec") is None
            if combined:
                fmt = fid
                container = _predict_container(f.get("ext"), None)
            else:
                if fam == "H.264":
                    audio_ext = "m4a" if any(
                        a.get("ext") in ("m4a", "mp4") for a in (info.get("formats") or [])
                        if a.get("acodec") not in (None, "none")) else audio_ext_default
                    fmt = f"{fid}+bestaudio[ext=m4a]/{fid}+bestaudio/{fid}"
                else:
                    audio_ext = audio_ext_default
                    fmt = f"{fid}+bestaudio/{fid}"
                fmt += f"/bestvideo[height<={h}]+bestaudio/best[height<={h}]"
                container = _predict_container(f.get("ext"), audio_ext)

            options.append({
                "label": f"{h}p{fps_tag} · {fam} · .{container}",
                "fmt": fmt,
                "height": h,
                "container": container,
            })
    return options


def _generic_quality_options(info):
    """Универсальные варианты качества для плейлистов: без конкретных
    format_id первого видео — селекторы по высоте подходят любому видео.

    «Лучшее доступное» уже универсален; добавляем «До Hp» по высотам,
    найденным у первого видео (образец — высотный фолбэк строки
    bestvideo[height<=h]+bestaudio/best[height<=h])."""
    heights = sorted({h for h in (_parse_height(f) for _, f in _video_formats(info)) if h},
                     reverse=True)
    options = [{"label": "Лучшее доступное",
                "fmt": "bestvideo+bestaudio/best",
                "height": None,
                "container": None}]
    for h in heights:
        options.append({
            "label": f"До {h}p",
            "fmt": f"bestvideo[height<={h}]+bestaudio/best[height<={h}]",
            "height": h,
            "container": None,
        })
    return options


# Клиенты YouTube, которыми yt-dlp пробует обойти проверку «вы не робот»
# (перебираются по очереди, если стандартный запрос её получил).
CLIENT_FALLBACK = (("tv",), ("android_vr",), ("web_embedded",))


def _is_bot_check(msg):
    m = msg.lower()
    return "not a bot" in m or ("sign in" in m and "confirm" in m)


def _is_login_required(msg):
    m = msg.lower()
    return "logged-in" in m or "login required" in m


def _vimeo_player_url(url):
    """Из ссылки vimeo.com делает плеерный URL (работает без входа в аккаунт)."""
    if "player.vimeo.com" in url:
        return None
    m = re.search(r"vimeo\.com/(?:video/)?(?:[^/?#]+/)*?(\d{4,})", url)
    if not m:
        return None
    return f"https://player.vimeo.com/video/{m.group(1)}"


def _instagram_embed_info(url):
    """Запасной анонимный путь для Instagram: embed-страница поста
    (instagram.com/p/<id>/embed/captioned/) часто отдаёт прямую mp4-ссылку
    даже тогда, когда основная страница требует входа.

    Возвращает (cdn_url, title, post_id) или None. Только для Reels/постов —
    у Stories embed-страницы нет, им нужны cookies."""
    m = re.search(r"instagram\.com/(?:p|tv|reels?)/([^/?#&]+)", url)
    if not m:
        return None
    post_id = m.group(1)
    try:
        from curl_cffi import requests as creq
        r = creq.get(f"https://www.instagram.com/p/{post_id}/embed/captioned/",
                     impersonate="chrome", timeout=30)
    except Exception:
        return None
    if r.status_code != 200:
        return None
    html = r.text

    def _unesc(s):
        prev = None
        while s != prev and len(s) < 4096:
            prev = s
            try:
                s = json.loads(f'"{s}"')
            except Exception:
                break
        return s

    cdn = None
    for pat in (r'"video_url":"((?:[^"\\]|\\.)*)"',
                r'"playable_url":"((?:[^"\\]|\\.)*)"',
                # URL может быть многократно JSON-экранирован (contextJSON —
                # JSON внутри JSON): допускаем любые \ / внутри, _unesc раскрутит;
                # хвостовые \ срезаем — они от экранированной закрывающей кавычки
                r'(https:[^"\'\s<>]+?\.(?:mp4|mov)[^"\'\s<>]*)'):
        for raw in re.findall(pat, html):
            u = _unesc(raw.rstrip("\\"))
            if u.startswith("http") and ("fbcdn" in u or "cdninstagram" in u):
                cdn = u
                break
        if cdn:
            break
    if not cdn:
        return None

    og = re.search(r'property="og:title" content="([^"]+)"', html)
    ttl = re.search(r"<title[^>]*>([^<]+)</title>", html)
    user = re.search(r'"username":"([^"]+)"', html) or \
        re.search(r'\\+"username\\+":\\+"([^"\\]+?)\\+"', html)
    title = _unesc(og.group(1)).strip() if og else ""
    if not title and user:
        title = f"Video by {_unesc(user.group(1))}"
    if not title and ttl:
        t = re.sub(r"\s*[•·|]\s*Instagram\s*$", "", _unesc(ttl.group(1))).strip()
        if t and t.lower() != "instagram":
            title = t
    return cdn, title or f"Instagram {post_id}", post_id


def _normalize_url(url):
    """Приводит ссылки к виду, который понимают экстракторы yt-dlp.

    Дзен: мобильный хост m.dzen.ru экстрактором не матчится — заменяем на dzen.ru."""
    if "m.dzen.ru" in url:
        url = url.replace("m.dzen.ru", "dzen.ru", 1)
    return url


def _install_cyrillic_shortcuts(root):
    """Ctrl+V/C/X/A на кириллической раскладке: Tk матчит ярлыки по
    латинским символам (<Control-Key-v>), которых на русской раскладке
    не существует — добавляем кириллическим клавишам те же виртуальные
    события (ЙЦУКЕН: клавиша V = «м», C = «с», X = «ч», A = «ф»)."""
    for keysyms, vevent in (
        (("Cyrillic_em", "Cyrillic_EM"), "<<Paste>>"),
        (("Cyrillic_es", "Cyrillic_ES"), "<<Copy>>"),
        (("Cyrillic_che", "Cyrillic_CHE"), "<<Cut>>"),
        (("Cyrillic_ef", "Cyrillic_EF"), "<<SelectAll>>"),
    ):
        for s in keysyms:
            for mod in ("Control-KeyPress-", "Control-Shift-KeyPress-"):
                try:
                    root.tk.call("event", "add", vevent, f"<{mod}{s}>")
                except Exception:
                    pass


def _safe_filename(name, max_len=180):
    """Готовит название ролика к имени файла: запрещённые в Windows
    символы → '_', хвостовые точки/пробелы, ограничение длины,
    зарезервированные имена (CON, NUL, …)."""
    name = re.sub(r'[<>:"/\\|?*]', "_", name).strip(" .")
    if len(name) > max_len:
        name = name[:max_len].rstrip(" .")
    up = name.upper()
    if up in ("CON", "PRN", "AUX", "NUL") or up.split(".")[0] in (
            "COM1", "COM2", "COM3", "COM4", "LPT1", "LPT2"):
        name = "_" + name
    return name or "video"


def _unique_base(folder, base, ext=None):
    """Свободное имя файла без расширения: при конфликте добавляет
    ' (1)', ' (2)'… чтобы старые файлы не перезаписывались.

    ext известен — конфликт по точному имени; ext=None (итоговое
    расширение определит yt-dlp) — конфликт по имени с любым расширением."""
    if ext:
        candidate, n = base, 1
        while os.path.exists(os.path.join(folder, f"{candidate}.{ext}")):
            candidate = f"{base} ({n})"
            n += 1
            if n > 999:
                break
        return candidate
    try:
        files = os.listdir(folder)
    except OSError:
        return base

    def clash(cand):
        low = cand.lower()
        cl = low + "."
        return any(f.lower() == low or f.lower().startswith(cl) for f in files)

    candidate, n = base, 1
    while clash(candidate):
        candidate = f"{base} ({n})"
        n += 1
        if n > 999:
            break
    return candidate


def _unique_dir(path):
    """Свободное имя папки: при конфликте добавляет '-2', '-3'…"""
    if not os.path.exists(path):
        return path
    n = 2
    while n <= 999:
        cand = f"{path}-{n}"
        if not os.path.exists(cand):
            return cand
        n += 1
    return path


def _playlist_target_dir(folder, playlist, can_continue, last_dir):
    """Папка для скачивания плейлиста: при докачке (сбой/отмена) — та же
    подпапка, иначе свободная (при конфликте — 'Название-2', 'Название-3'…)."""
    if can_continue and last_dir and os.path.isdir(last_dir):
        return last_dir
    return _unique_dir(os.path.join(
        folder, _safe_filename(playlist.get("title") or "",
                               max_len=_dir_name_cap(folder))))


def _rename_with_index(pl_dir, cur_path, prefix, real_title):
    """Переименовывает скачанный файл в «prefix + реальное название».

    Используется в режиме плейлиста: название из плоского списка может
    отсутствовать (тогда файл назван по id) — настоящее название берётся
    из yt-dlp после скачивания. Возвращает итоговый путь."""
    ext = os.path.splitext(cur_path)[1].lstrip(".")
    desired_base = _fit_name(_safe_filename(prefix + real_title), pl_dir)
    desired = desired_base + ("." + ext if ext else "")
    if os.path.basename(cur_path).lower() == desired.lower():
        return cur_path  # уже назван правильно
    if not os.path.isfile(cur_path):
        return cur_path
    new_base = _unique_base(pl_dir, desired_base, ext or None)
    new_path = os.path.join(pl_dir, new_base + ("." + ext if ext else ""))
    if new_path == cur_path:
        return cur_path
    try:
        os.rename(cur_path, new_path)
        return new_path
    except Exception:
        return cur_path


def _parse_timecode(s):
    """'ЧЧ:ММ:СС', 'ММ:СС', 'СС' (доли секунды — через точку) → секунды или None."""
    s = (s or "").strip().replace(",", ".")
    if not s:
        return None
    parts = s.split(":")
    if not 1 <= len(parts) <= 3:
        return None
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None
    if any(n < 0 for n in nums):
        return None
    while len(nums) < 3:
        nums.insert(0, 0.0)
    return nums[0] * 3600 + nums[1] * 60 + nums[2]


def _fmt_tc_file(sec):
    """Секунды → 'ЧЧ-ММ-СС' для имени файла (двоеточия в именах запрещены)."""
    sec = max(0, int(round(sec)))
    return f"{sec // 3600:02d}-{sec % 3600 // 60:02d}-{sec % 60:02d}"


def _cut_fragment(ffmpeg, src, dst, start, end, exact=False):
    """Вырезает фрагмент [start, end] (секунды; end=None — до конца) из src
    в dst. exact=False — потоковое копирование без перекодирования (быстро,
    без потери качества, границы округляются до ключевых кадров);
    exact=True — точная подрезка с перекодированием (медленнее).
    Возвращает True при успехе."""
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error",
           "-ss", f"{max(0.0, start):.3f}", "-i", src]
    if end is not None:
        cmd += ["-t", f"{max(0.0, end - start):.3f}"]
    if exact:
        if dst.lower().endswith(".mp3"):
            cmd += ["-c:a", "libmp3lame", "-b:a", "192k"]
        elif dst.lower().endswith((".m4a", ".aac", ".ogg", ".opus", ".wav")):
            cmd += ["-c:a", "aac", "-b:a", "192k"]
        else:
            cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                    "-c:a", "aac", "-b:a", "192k"]
    else:
        cmd += ["-c", "copy"]
    cmd += ["-avoid_negative_ts", "make_zero", "-y", dst]
    try:
        proc = subprocess.run(cmd, capture_output=True)
    except Exception:
        return False
    return proc.returncode == 0 and os.path.isfile(dst) and os.path.getsize(dst) > 0


def detect_browsers():
    """Браузеры, чьи cookies можно использовать (по наличию папок профилей)."""
    la = os.environ.get("LOCALAPPDATA", "")
    ra = os.environ.get("APPDATA", "")
    checks = [
        ("edge", os.path.join(la, "Microsoft", "Edge", "User Data")),
        ("chrome", os.path.join(la, "Google", "Chrome", "User Data")),
        ("firefox", os.path.join(ra, "Mozilla", "Firefox")),
        ("yandex", os.path.join(la, "Yandex", "YandexBrowser", "User Data")),
        ("brave", os.path.join(la, "BraveSoftware", "Brave-Browser", "User Data")),
        ("vivaldi", os.path.join(la, "Vivaldi", "User Data")),
        ("opera", os.path.join(ra, "Opera Software")),
    ]
    return [name for name, p in checks if p and os.path.isdir(p)]


def _attempt_sequence(clients_hint, cookies_browser):
    if cookies_browser:
        return [(clients_hint, cookies_browser)]
    if clients_hint:
        return [(clients_hint, None)]
    return [(None, None)] + [(c, None) for c in CLIENT_FALLBACK]


def run_ydl(url, base_opts, download, clients_hint=None, cookies_browser=None, warn=None):
    """Извлечение/скачивание с перебором клиентов YouTube при проверке «робот»,
    с повтором через плеерный URL для Vimeo (анонимный API Vimeo закрыт) и
    с запасной анонимной embed-страницей для Instagram.

    Возвращает (info, использованные_клиенты)."""
    first_err = None
    bot_err = None

    def _try_instagram_embed(msg):
        """Если Instagram не отдал видео анонимно — пробуем embed-страницу."""
        if "instagram" not in msg.lower():
            return None
        fb = _instagram_embed_info(url)
        if not fb:
            return None
        cdn, title, post_id = fb
        if warn:
            warn("Instagram: основная страница требует вход — пробую анонимную "
                 "embed-страницу поста…")
        opts = {k: v for k, v in base_opts.items() if k != "cookiesfrombrowser"}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl2:
                info = ydl2.extract_info(cdn, download=download)
            if isinstance(info, dict):
                if not download:
                    info["title"] = title
                    info["id"] = post_id
                return info, None
        except Exception:
            pass
        return None

    for clients, cookies in _attempt_sequence(clients_hint, cookies_browser):
        opts = dict(base_opts)
        if clients:
            opts["extractor_args"] = {"youtube": {"player_client": list(clients)}}
        if cookies:
            opts["cookiesfrombrowser"] = (cookies,)
        urls_to_try = [url]
        insecure_warned = False
        while urls_to_try:
            current_url = urls_to_try.pop(0)
            while True:
                try:
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        info = ydl.extract_info(current_url, download=download)
                    return info, clients
                except yt_dlp.utils.DownloadError as e:
                    msg = str(e)
                    # Страховка: если сайт отдаёт неполную TLS-цепочку (расширенный
                    # бандл обычно решает это заранее), повторяем без проверки SSL.
                    if (not insecure_warned and "certificate verify failed" in msg.lower()
                            and not opts.get("nocheckcertificate")):
                        insecure_warned = True
                        opts["nocheckcertificate"] = True
                        if warn:
                            warn("Сервер отдал неполный сертификат — повторяю с отключённой "
                                 "проверкой SSL (проблема на стороне сайта).")
                        continue
                    if first_err is None:
                        first_err = e
                    if "unsupported url" in msg.lower():
                        raise
                    # Vimeo: API требует вход — пробуем плеерный URL без логина
                    if _is_login_required(msg) and current_url == url:
                        player_url = _vimeo_player_url(url)
                        if player_url:
                            urls_to_try.append(player_url)
                            if warn:
                                warn("Vimeo закрыл анонимный доступ к API — пробую через плеер Vimeo…")
                    if _is_bot_check(msg):
                        bot_err = e
                        break  # пробуем следующий клиент
                    if clients is None and not cookies and not urls_to_try:
                        fb_info = _try_instagram_embed(msg)
                        if fb_info:
                            return fb_info
                        raise first_err
                    break  # следующая попытка (следующий клиент/куки/URL)
    fb_info = _try_instagram_embed(str(bot_err or first_err or ""))
    if fb_info:
        return fb_info
    raise bot_err or first_err


def _build_proxy_url(enabled, ip, port, login, password):
    """Собирает адрес SOCKS5-прокси из полей настроек.

    Возвращает (url | None, текст ошибки | None):
    enabled=False или пустые поля → (None, None) — прокси не используется."""
    if not enabled:
        return None, None
    ip = (ip or "").strip()
    port = (port or "").strip()
    login = (login or "").strip()
    if not ip:
        return None, "Укажите IP-адрес прокси."
    if not port.isdigit() or not (1 <= int(port) <= 65535):
        return None, "Неверный порт прокси (число 1–65535)."
    auth = ""
    if login:
        auth = (urllib.parse.quote(login, safe="") + ":" +
                urllib.parse.quote((password or "").strip(), safe="") + "@")
    return f"socks5://{auth}{ip}:{port}", None


# --- расшифровка речи (faster-whisper, локально и офлайн) ---------------------

_STT_MODEL_SIZES = {"fast": "tiny", "base": "base", "small": "small"}
_STT_MODELS = {}

# язык речи: ключ из выпадающего списка → код языка для faster-whisper
# (None — модель определяет язык сама по первым секундам)
_STT_LANG_CODES = {"auto": None, "ru": "ru", "en": "en", "zh": "zh", "ja": "ja"}
_STT_LANG_NAMES = {"ru": "русский", "en": "английский",
                   "zh": "китайский", "ja": "японский"}
# языки, в которых слова не разделяются пробелами (китайский и японский)
_STT_NO_SPACE_LANGS = {"zh", "ja", "yue"}

# --- GigaAM Multilingual-v2 (движок по умолчанию, ru + 20 языков) -----------
# Пакет gigaam (MIT, salute-developers) вендорен в src/gigaam; веса
# (1,47 ГБ) скачиваются с CDN Сбера при первом использовании и кэшируются
# в ~/.cache/gigaam. PyTorch нужен только этому движку.
_GIGAAM_NAME = "multilingual_v2_rnnt"
_GIGAAM_CKPT_URL = ("https://cdn.chatwm.opensmodel.sberdevices.ru/"
                    "GigaAM/multilingual_v2_rnnt.ckpt")
_GIGAAM_CKPT_SIZE = 1574887968
_GIGAAM_CKPT_DIR = os.path.join(os.path.expanduser("~"), ".cache", "gigaam")
_GIGAAM_MODELS = {}


def _gigaam_ckpt_path():
    return os.path.join(_GIGAAM_CKPT_DIR, _GIGAAM_NAME + ".ckpt")


def _download_gigaam_ckpt(show):
    """Скачивает чекпоинт GigaAM (1,47 ГБ) с докачкой и процентами;
    возвращает путь к нему."""
    os.makedirs(_GIGAAM_CKPT_DIR, exist_ok=True)
    dest = _gigaam_ckpt_path()
    if os.path.isfile(dest) and os.path.getsize(dest) == _GIGAAM_CKPT_SIZE:
        return dest
    tmp = dest + ".part"
    got = os.path.getsize(tmp) if os.path.isfile(tmp) else 0
    import urllib.request
    headers = {"Range": "bytes=%d-" % got} if got else {}
    req = urllib.request.Request(_GIGAAM_CKPT_URL, headers=headers)
    show("Скачиваю модель GigaAM: %d%%…"
         % min(int(got * 100 / _GIGAAM_CKPT_SIZE), 100), True)
    with urllib.request.urlopen(req, timeout=60) as r, \
            open(tmp, "ab" if got else "wb") as f:
        total = int(r.headers.get("Content-Length") or 0) + got
        if total < _GIGAAM_CKPT_SIZE:
            total = _GIGAAM_CKPT_SIZE
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            show("Скачиваю модель GigaAM: %d%%…"
                 % min(int(got * 100 / total), 100))
    if os.path.getsize(tmp) != _GIGAAM_CKPT_SIZE:
        raise RuntimeError("размер скачанного файла не совпал")
    os.replace(tmp, dest)
    return dest


def _gigaam_bundled_ckpt():
    """Чекпоинт GigaAM, поставляемый вместе с программой
    (models/gigaam/ рядом с exe), или None — тогда модель
    скачивается в кэш при первом использовании."""
    for d in _stt_app_dirs():
        p = os.path.join(d, "gigaam", _GIGAAM_NAME + ".ckpt")
        if os.path.isfile(p) and os.path.getsize(p) > 100_000_000:
            return p
    return None


def _run_stt_worker(task_path):
    """Режим --stt-worker (внутренний, отдельный процесс): torch и модель
    GigaAM занимают ОЗУ только здесь и полностью освобождаются при
    выходе — основной процесс остаётся лёгким, и Whisper-фолбэк работает
    даже на машинах с малой памятью."""
    out = {"words": None, "error": None}
    try:
        with open(task_path, encoding="utf-8") as f:
            task = json.load(f)
        import gigaam
        model = gigaam.load_model(task["ckpt"], download_root=_GIGAAM_CKPT_DIR)
        audio = gigaam.load_audio(task["audio"])
        dur = len(audio) / 16000.0
        if dur <= 30:
            r = model.transcribe(task["audio"], word_timestamps=True)
        else:
            r = model.transcribe_longform(task["audio"], word_timestamps=True)
        head = r.get("e2e") or next(iter(r.values()))
        out["words"] = [[w.start, w.end, w.text.strip()]
                        for w in (head.words or []) if w.text.strip()]
    except Exception as e:
        out["error"] = str(e)[:400]
    with open(task_path + ".result", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)




def _stt_log(msg):
    """Диагностический журнал расшифровки (%TEMP%\\givideo_stt.log) —
    помогает найти место сбоя, если он повторится."""
    try:
        p = os.path.join(tempfile.gettempdir(), "givideo_stt.log")
        if os.path.exists(p) and os.path.getsize(p) > 300 * 1024:
            os.remove(p)
        with open(p, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + msg + "\n")
    except Exception:
        pass


def _stt_get_model(size):
    """Загружает модель распознавания (кэшируется на всю сессию).
    Порядок: модель из папки поставки models\faster-whisper-<size>
    (рядом с программой, без сети) → кэш HuggingFace (офлайн) →
    скачивание (делает вызывающий код — там есть прогресс и «Отмена»)."""
    if size in _STT_MODELS:
        return _STT_MODELS[size]
    from faster_whisper import WhisperModel
    local = _stt_local_model_dir(size)
    if local:
        _stt_log("модель из поставки: " + local)
        m = WhisperModel(local, device="cpu", compute_type="int8")
        _STT_MODELS[size] = m
        return m
    _stt_offline()  # кэш HF полон — без сетевых проверок
    _stt_log("модель из кэша HuggingFace (офлайн)")
    m = WhisperModel(size, device="cpu", compute_type="int8")
    _STT_MODELS[size] = m
    return m


def _stt_app_dirs():
    """Папки, где программа ищет встроенные модели (по порядку):
    рядом с exe (сборка) и в корне проекта (исходники)."""
    dirs = []
    if getattr(sys, "frozen", False):
        dirs.append(os.path.join(os.path.dirname(sys.executable), "models"))
    try:
        dirs.append(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "models"))
    except Exception:
        pass
    try:
        dirs.append(os.path.join(sys._MEIPASS, "models"))  # noqa: SLF001
    except Exception:
        pass
    return dirs


def _stt_local_model_dir(size):
    """Папка модели, поставляемой вместе с программой, или None.
    Модель должна содержать model.bin и config.json."""
    want = "faster-whisper-" + size
    for d in _stt_app_dirs():
        p = os.path.join(d, want)
        if os.path.isfile(os.path.join(p, "model.bin")) and \
                os.path.isfile(os.path.join(p, "config.json")):
            return p
    return None


def _stt_model_cached(size):
    """Файлы модели уже в кэше HuggingFace (проверка без сети)?"""
    import glob
    try:
        from huggingface_hub import constants
        base = constants.HF_HUB_CACHE
    except Exception:
        base = os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "hub")
    snap = os.path.join(base, "models--Systran--faster-whisper-" + size, "snapshots")
    if not os.path.isdir(snap):
        return False
    for rev in os.listdir(snap):
        d = os.path.join(snap, rev)
        if os.path.isfile(os.path.join(d, "model.bin")) and \
                os.path.isfile(os.path.join(d, "config.json")) and \
                os.path.isfile(os.path.join(d, "tokenizer.json")) and \
                os.path.isfile(os.path.join(d, "vocabulary.txt")):
            return True
    return False


def _stt_offline():
    """Переводит HuggingFace в офлайн-режим: кэш уже полон, любые его
    сетевые проверки (могущие зависнуть) отключаются. Работает и когда
    константа читается при импорте, и после."""
    os.environ["HF_HUB_OFFLINE"] = "1"
    try:
        from huggingface_hub import constants
        constants.HF_HUB_OFFLINE = True
    except Exception:
        pass


def _download_model_with_progress(model_size, on_progress):
    """Готовит модель: сначала кэш БЕЗ СЕТИ (мгновенно, если скачана
    ранее), при отсутствии — скачивание с процентами. WhisperModel при
    первом использовании качает её же, но молча — из-за этого программа
    выглядела зависшей; а сетевая проверка обновления могла зависнуть
    даже при уже скачанной модели."""
    import time as _t
    from huggingface_hub import snapshot_download
    from tqdm import tqdm
    state = {"t": 0.0}

    class _ProgressTqdm(tqdm):
        def update(self, n=1):
            super().update(n)
            now = _t.time()
            if self.total and now - state["t"] > 0.5:
                state["t"] = now
                on_progress(int(self.n / self.total * 100))

    repo = "Systran/faster-whisper-" + model_size
    try:
        snapshot_download(repo_id=repo, tqdm_class=_ProgressTqdm,
                          local_files_only=True)
        return
    except Exception:
        pass
    snapshot_download(repo_id=repo, tqdm_class=_ProgressTqdm)


def _fmt_stt_time(t):
    """0:00 / 1:05 / 1:02:03."""
    t = int(t)
    if t >= 3600:
        return "%d:%02d:%02d" % (t // 3600, t % 3600 // 60, t % 60)
    return "%d:%02d" % (t // 60, t % 60)


def _stt_buckets(words, sep=" "):
    """Слова [(начало, конец, текст)] → [(сек_окна, текст)] с окнами по
    10 секунд: слово попадает в окно, на котором оно началось; окна
    без слов пропускаются. sep — разделитель слов (для языков без
    пробелов — китайский, японский — передаётся "")."""
    buckets = {}
    for start, _end, word in words:
        buckets.setdefault(int(start // 10) * 10, []).append(word.strip())
    return [(t, sep.join(buckets[t])) for t in sorted(buckets)]


def _write_transcript_txt(path, url, text):
    """Записывает расшифровку в TXT (открывается Блокнотом): первая строка —
    ссылка на видео, далее — текст речи (без таймкодов), разбитый на
    читаемые строки по ~80 символов — как страница в Word. UTF-8 с BOM,
    переводы строк Windows — для максимальной совместимости."""
    wrapped = textwrap.fill(text, width=80)
    with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:
        if url:
            f.write("Видео: " + url + "\r\n\r\n")
        f.write(wrapped + "\r\n")
    return path


def _rtf_escape(s):
    """Текст → безопасный RTF: спецсимволы \\ { }, переводы строк — в
    \\par; кириллица и прочие символы cp1251 — в классические \\xhh-коды
    (это понимают Word, WordPad и LibreOffice на любой локали Windows),
    редкие символы вне cp1251 — в \\u-эскейпы с подстановкой «?».
    Файл остаётся чистым ASCII."""
    out = []
    for c in s:
        o = ord(c)
        if c in "\\{}":
            out.append("\\" + c)
        elif o == 10:
            out.append("\\par ")
        elif o < 32:
            out.append(" ")
        elif o < 128:
            out.append(c)
        else:
            try:
                out.extend("\\'%02x" % b for b in c.encode("cp1251"))
            except UnicodeEncodeError:
                # символа нет в cp1251 — юникод-эскейп с fallback «?»
                units = ([o] if o <= 0xFFFF else
                         [(0xD800 + ((o - 0x10000) >> 10)),
                          (0xDC00 + ((o - 0x10000) & 0x3FF))])
                for u in units:
                    out.append("\\u%d?\\'3f" % (u - 0x10000 if u > 0x7FFF else u))
    return "".join(out)


def _write_transcript_rtf(path, url, text):
    """Записывает расшифровку в RTF — тот же текст, что и в TXT (первая
    строка — ссылка на видео, далее текст речи без таймкодов строками
    по ~80 символов). Открывается в Microsoft Word (а также WordPad и
    LibreOffice) — для тех, кому привычнее читать там, чем в Блокноте.
    Шрифт Calibri 11 — как обычная страница Word."""
    wrapped = textwrap.fill(text, width=80)
    parts = [
        "{\\rtf1\\ansi\\ansicpg1251\\deff0\\uc1"
        "{\\fonttbl{\\f0\\fswiss\\fcharset204 Calibri;}}"
        "\\f0\\fs22\n",
    ]
    if url:
        parts.append(_rtf_escape("Видео: " + url) + "\\par\\par\n")
    for line in wrapped.split("\n"):
        parts.append(_rtf_escape(line) + "\\par\n")
    parts.append("}")
    with open(path, "w", encoding="ascii", newline="\r\n") as f:
        f.write("".join(parts))
    return path


def _html_escape(s):
    """Текст → безопасный HTML: экранируются & < > и кавычка."""
    return (s.replace("&", "&amp;").replace("<", "&lt;")
             .replace(">", "&gt;").replace('"', "&quot;"))


def _write_transcript_html(path, buckets, media_name, title, url="", up=False):
    """Записывает расшифровку в HTML: встроенный плеер с видеофайлом
    (лежит в той же папке, или на папку выше при up=True — для файлов
    во вложенной папке «перевод»), кликабельные таймкоды — нажатие
    перематывает воспроизведение на это место — и ссылка на страницу
    видео. UTF-8. Возвращает путь."""
    import urllib.parse
    src = urllib.parse.quote(("../" if up else "") + media_name)
    tag = "audio" if media_name.lower().endswith(
        (".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus")) else "video"
    parts = [
        '<!DOCTYPE html>\n<html lang="ru">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<title>' + _html_escape(title) + ' — расшифровка</title>\n'
        '<style>\n'
        '  body { font-family: "Segoe UI", Arial, sans-serif; max-width: 860px;\n'
        '         margin: 0 auto; padding: 16px; color: #1c1e21; background: #fff; }\n'
        '  h1 { font-size: 20px; margin: 4px 0 12px; }\n'
        '  h3 { font-size: 16px; margin: 6px 0; }\n'
        '  video, audio { width: 100%; max-width: 720px; display: block;\n'
        '                 margin: 10px 0 16px; }\n'
        '  p.entry { margin: 12px 0; line-height: 1.5; }\n'
        '  a.tc { color: #1a6ee0; font-weight: 600; text-decoration: none;\n'
        '         cursor: pointer; }\n'
        '  a.tc:hover { text-decoration: underline; }\n'
        '</style>\n</head>\n<body>\n'
        '<h1>' + _html_escape(title) + '</h1>\n'
        + ('<p class="src">Видео: <a href="' + _html_escape(url) +
           '" target="_blank" rel="noopener">' + _html_escape(url) +
           '</a></p>\n' if url else '') +
        '<' + tag + ' id="v" controls preload="metadata">'
        '<source src="' + src + '"></' + tag + '>\n'
        '<h3>Расшифровка речи (нажмите на таймкод, чтобы перемотать)</h3>\n'
    ]
    for sec, text in buckets:
        parts.append('<p class="entry"><a class="tc" onclick="go(%d)">%s</a>'
                     ' %s</p>\n' % (sec, _fmt_stt_time(sec), _html_escape(text)))
    parts.append(
        '<script>\n'
        'const v = document.getElementById("v");\n'
        'function go(t) { try { v.currentTime = t; v.play(); } catch (e) {} }\n'
        '</script>\n</body>\n</html>\n')
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(parts))
    return path


def _rename_dir(cur_dir, desired_base):
    """Переименовывает папку ролика по реальному названию (при конфликте
    — уникальное имя). Возвращает итоговый путь."""
    if not os.path.isdir(cur_dir):
        return cur_dir
    cur_name = os.path.basename(cur_dir)
    desired = _safe_filename(desired_base,
                             max_len=_dir_name_cap(os.path.dirname(cur_dir)))
    if cur_name == desired:
        return cur_dir
    new_dir = _unique_dir(os.path.join(os.path.dirname(cur_dir), desired))
    try:
        os.rename(cur_dir, new_dir)
        return new_dir
    except Exception:
        return cur_dir


# Лимит длины пути Windows (MAX_PATH 260): на системах без включённой
# поддержки длинных путей открытие более длинного пути даёт
# FileNotFoundError [Errno 2]. У yt-dlp у промежуточных файлов длинные
# суффиксы — «.<формат-id>.<ext>» (например «.fdash_ondemand-video_low.mp4»)
# плюс «.part» и «-FragNN.part», поэтому резервируем под них место.
_PATH_LIMIT = 250
_PATH_RESERVE = 60


def _dir_name_cap(folder):
    """Предел длины имени подпапки (названа по ролику/плейлисту): внутри
    неё будет файл с тем же названием — на долю папки отдаём 2/3 бюджета
    пути, остальное — имени файла."""
    return max(40, min(180, (_PATH_LIMIT - len(folder) - 1 - _PATH_RESERVE)
                       * 2 // 3))


def _fit_name(base, out_dir, reserve=_PATH_RESERVE, floor=40):
    """Обрезает базовое имя файла под свободный бюджет пути out_dir —
    чтобы полный путь с суффиксами yt-dlp гарантированно не превысил
    лимит Windows MAX_PATH. Не меняет имя, если оно и так короткое."""
    budget = _PATH_LIMIT - len(out_dir) - 1 - reserve
    if len(base) <= budget:
        return base
    trimmed = base[:max(floor, budget)].rstrip(" .")
    return trimmed or base[:floor]


# --- перевод распознанной речи (v5.0 beta) -----------------------------------
# Перевод выполняется ОНЛАЙН через публичный эндпоинт Google Переводчика
# (client=gtx): текст расшифровки отправляется в сервис перевода.
# У собственного распознавания (faster-whisper) встроенный перевод есть
# только на английский, а пользователю нужен выбор целевого языка.

# выпадающий список «На язык:» → код целевого языка перевода
_TR_LANGS = {
    "Русский": "ru", "Английский": "en", "Китайский": "zh", "Японский": "ja",
    "Немецкий": "de", "Французский": "fr", "Испанский": "es",
    "Корейский": "ko",
}
_TR_CHUNK = 4000        # символы в одном запросе (лимит сервиса ~5000)
_TR_RETRIES = 3         # повторы одного куска при сбое сети
_TR_TIMEOUT = 30        # секунд на запрос


def _tr_chunks(text, limit=_TR_CHUNK):
    """Длинный текст → куски не длиннее limit: режется по строкам
    (границы предложений в расшифровке), склейка кусков сохраняет
    пробелы между строками."""
    lines = text.split("\n")
    chunks, cur = [], ""
    for ln in lines:
        cand = (cur + "\n" + ln) if cur else ln
        if len(cand) <= limit:
            cur = cand
        else:
            if cur:
                chunks.append(cur)
            while len(ln) > limit:
                # строка сама длиннее лимита (такое почти не встречается)
                chunks.append(ln[:limit])
                ln = ln[limit:]
            cur = ln
    if cur:
        chunks.append(cur)
    return chunks


def _tr_parse_response(raw):
    """Разбирает ответ сервиса: JSON [[["перевод","оригинал",...],...],...]
    → переведённый текст (склейка сегментов без потери пробелов)."""
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, list) or not data or not isinstance(data[0], list):
        raise ValueError("неожиданный формат ответа перевода")
    parts = []
    for seg in data[0]:
        if seg and isinstance(seg, list) and seg[0]:
            parts.append(seg[0])
    return "".join(parts)


def _tr_google(text, target, src="auto", cancel=None, log=None):
    """Переводит text на язык target («ru», «en», …) через публичный
    эндпоинт Google Переводчика. Длинный текст режется на куски;
    между кусками проверяется cancel (функция без аргументов, вернёт
    True — перевод отменён). Возвращает переведённый текст.
    Может поднять Exception — перевод не удался."""
    chunks = _tr_chunks(text)
    out = []
    for i, chunk in enumerate(chunks, 1):
        if cancel and cancel():
            raise yt_dlp.utils.DownloadCancelled("Отменено пользователем")
        data = urllib.parse.urlencode(
            {"q": chunk}).encode("utf-8")
        url = ("https://translate.googleapis.com/translate_a/single"
               "?client=gtx&sl=%s&tl=%s&dt=t" % (src, target))
        last_err = None
        for attempt in range(1, _TR_RETRIES + 1):
            try:
                req = urllib.request.Request(
                    url, data=data,
                    headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=_TR_TIMEOUT) as r:
                    out.append(_tr_parse_response(r.read()))
                last_err = None
                break
            except Exception as e:
                last_err = e
                if log:
                    log("кусок %d/%d, попытка %d не удалась: %s"
                        % (i, len(chunks), attempt, str(e)[:120]))
                time.sleep(2 * attempt)
        if last_err is not None:
            raise Exception("сервис перевода недоступен (%s)"
                            % str(last_err)[:120])
        if log and len(chunks) > 1:
            log("переведено кусков: %d из %d" % (i, len(chunks)))
    return "".join(out)


def _check_indicator_images(dark, size=13):
    """Картинки индикатора ttk.Checkbutton: пустой квадрат и квадрат с
    заполненным квадратиком внутри (вместо крестика движка clam).
    Рисуются в 4x и уменьшаются, запечены под светлую/тёмную тему.
    Возвращает dict off/on/off_dis/on_dis с ImageTk.PhotoImage
    (вызывать после создания окна)."""
    from PIL import Image, ImageDraw, ImageTk

    if dark:
        box_bg, border, mark = "#3a3a3a", "#8a8a8a", "#e8e8e8"
        page = "#2b2b2b"
    else:
        box_bg, border, mark = "#ffffff", "#909090", "#1a1a1a"
        page = "#f0f0f0"
    s = 4
    W = size * s

    def dim(c):
        return _blend_hex(c, page, 0.5)

    def box(bbg, bcol, mcol):
        img = Image.new("RGB", (W, W), page)
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, W - 1, W - 1], fill=bbg, outline=bcol, width=s)
        if mcol:
            m = 4 * s
            d.rectangle([m, m, W - 1 - m, W - 1 - m], fill=mcol)
        return ImageTk.PhotoImage(img.resize((size, size), Image.LANCZOS))

    return {
        "off": box(box_bg, border, None),
        "on": box(box_bg, border, mark),
        "off_dis": box(dim(box_bg), dim(border), None),
        "on_dis": box(dim(box_bg), dim(border), dim(mark)),
    }


def _subst_indicator(layout, elem):
    """В раскладке ttk заменяет элемент Checkbutton.indicator на свой
    (рекурсивно; раскладка — список кортежей (имя, opts) с children)."""
    if isinstance(layout, list):
        return [_subst_indicator(item, elem) for item in layout]
    if isinstance(layout, tuple):
        name, opts = layout
        if name == "Checkbutton.indicator":
            return (elem, dict(opts))
        new_opts = {}
        for k, v in opts.items():
            if k == "children":
                new_opts[k] = [_subst_indicator(child, elem) for child in v]
            else:
                new_opts[k] = v
        return (name, new_opts)
    return layout


def _blend_hex(c1, c2, t):
    """Смешивает цвета формата #rrggbb: t=0 — c1, t=1 — c2."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(a[i] + (b[i] - a[i]) * t)
                                   for i in range(3))


def _eye_icon_photo(open_eye, color="#111111", bg="#f0f0f0", size=20):
    """Значок кнопки «показать пароль»: открытый глаз (миндалина, зрачок,
    ресницы-лучи) или закрытый (та же миндалина без зрачка, ресницы вниз).
    Рисуется в 4x и уменьшается — края чёткие и сглаженные. bg — цвет
    кнопки: значок запекается на нём без прозрачности, потому что Tk
    дизерингует полупрозрачные пиксели PhotoImage (шахматный шум на
    тёмном фоне). Возвращает ImageTk.PhotoImage (вызывать после создания
    окна)."""
    import math

    from PIL import Image, ImageDraw, ImageTk

    def bezier(p0, p1, p2, n=28):
        return [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
                 (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1])
                for t in (i / (n - 1) for i in range(n))]

    s = 4
    img = Image.new("RGB", (32 * s, 32 * s), bg)
    d = ImageDraw.Draw(img)
    w = round(1.9 * s)

    if open_eye:
        top = bezier((7, 16), (16, 7.6), (25, 16))
        bot = bezier((7, 16), (16, 24.4), (25, 16))
        d.line([(x * s, y * s) for x, y in top], fill=color, width=w,
               joint="curve")
        d.line([(x * s, y * s) for x, y in bot], fill=color, width=w,
               joint="curve")
        r = 3.6
        d.ellipse([(16 - r) * s, (16 - r) * s, (16 + r) * s, (16 + r) * s],
                  fill=color)
        hr = 1.1  # блик на зрачке
        d.ellipse([(14.8 - hr) * s, (14.8 - hr) * s,
                   (14.8 + hr) * s, (14.8 + hr) * s],
                  fill=(255, 255, 255, 255))
        for a in (185, 215, 242, 270, 298, 325, 355):  # ресницы-лучи
            r1, r2 = 10.8, 14.6
            x1 = (16 + r1 * math.cos(math.radians(a))) * s
            y1 = (16 + r1 * math.sin(math.radians(a))) * s
            x2 = (16 + r2 * math.cos(math.radians(a))) * s
            y2 = (16 + r2 * math.sin(math.radians(a))) * s
            d.line([x1, y1, x2, y2], fill=color, width=w)
    else:
        # закрытый глаз: та же миндалина (без зрачка) + ресницы веером вниз
        # от нижней дуги — направление каждой ресницы от центра глаза
        top = bezier((7, 16), (16, 7.6), (25, 16))
        bot = bezier((7, 16), (16, 24.4), (25, 16))
        d.line([(x * s, y * s) for x, y in top], fill=color, width=w,
               joint="curve")
        d.line([(x * s, y * s) for x, y in bot], fill=color, width=w,
               joint="curve")
        for t in (0.08, 0.25, 0.41, 0.59, 0.75, 0.92):
            px = (1 - t) ** 2 * 7 + 2 * (1 - t) * t * 16 + t * t * 25
            py = (1 - t) ** 2 * 16 + 2 * (1 - t) * t * 24.4 + t * t * 16
            dx, dy = px - 16, py - 16
            norm = (dx * dx + dy * dy) ** 0.5 or 1
            dx, dy = dx / norm, dy / norm
            d.line([px * s, py * s, (px + dx * 5.5) * s, (py + dy * 5.5) * s],
                   fill=color, width=w)

    return ImageTk.PhotoImage(img.resize((size, size), Image.LANCZOS))


def fetch_info(url, cookies_browser=None, warn=None, proxy=None):
    """Полная информация о видео или плейлисте.

    Возвращает (info, clients, playlist), где playlist — None для
    одиночного видео, иначе {"title": …, "entries": [{"url", "title",
    "id"}, …]} — плоский список видео плейлиста (быстрая экстракция)."""
    fast_opts = {
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 30,
        "skip_download": True,
        "extract_flat": "in_playlist",
    }
    if proxy:
        fast_opts["proxy"] = proxy

    def _collect_playlist(pl):
        entries = []
        for e in (pl.get("entries") or []):
            if not e:
                continue
            u = e.get("url") or e.get("webpage_url") or ""
            if not u and e.get("id"):
                u = f"https://www.youtube.com/watch?v={e['id']}"
            entries.append({"url": u, "title": e.get("title") or e.get("id") or "видео",
                            "id": e.get("id") or ""})
        if not entries:
            raise yt_dlp.utils.YoutubeDLError("Плейлист пуст или недоступен")
        return {"title": pl.get("title") or "Плейлист", "entries": entries}

    # 1) быстрая плоская проба: распознаёт плейлист за 1–3 запроса,
    #    не разворачивая каждое видео; одиночное видео приходит сразу
    #    с полной информацией
    flat, clients = run_ydl(
        url, fast_opts, download=False, cookies_browser=cookies_browser, warn=warn)

    if flat.get("_type") == "playlist" or "entries" in flat:
        playlist = _collect_playlist(flat)
        first_url = playlist["entries"][0]["url"]
        full_opts = {
            "quiet": True, "no_warnings": True, "noplaylist": True,
            "socket_timeout": 30, "skip_download": True,
        }
        if proxy:
            full_opts["proxy"] = proxy
        info, clients = run_ydl(
            first_url, full_opts, download=False,
            cookies_browser=cookies_browser, warn=warn)
        return info, clients, playlist

    # 2) одиночное видео; для YouTube-ссылок с list= проверяем наличие
    #    плейлиста (один дополнительный запрос)
    m = re.search(r"[?&]list=([A-Za-z0-9_-]+)", url)
    if m and "youtube.com" in url.lower():
        try:
            pl = run_ydl(
                f"https://www.youtube.com/playlist?list={m.group(1)}",
                fast_opts, download=False, cookies_browser=cookies_browser, warn=warn)
            if pl.get("_type") == "playlist" or "entries" in pl:
                playlist = _collect_playlist(pl)
                return flat, clients, playlist
        except Exception:
            pass
    return flat, clients, None


def error_hint(msg):
    m = msg.lower()
    # сначала сайт-специфичные ветки, затем общие эвристики: подстроки вроде
    # «age» (совпадает с «page») не должны перехватывать чужие сообщения
    if _is_bot_check(msg):
        return ("\nYouTube требует проверку «вы не робот». В поле «Cookies браузера» выберите браузер, "
                "в котором вы залогинены в YouTube, и нажмите «Найти видео» ещё раз.")
    if "vimeo" in m and _is_login_required(msg):
        return ("\nVimeo требует вход для этого видео. Часть видео качается без входа "
                "(программа пробует сама через плеер Vimeo). Если не получилось — выберите "
                "в поле «Cookies браузера» браузер, где вы залогинены на Vimeo, и повторите.")
    if "app bound" in m or "failed to decrypt" in m or ("cookie" in m and "decrypt" in m):
        return "\nНе удалось прочитать cookies браузера. Попробуйте другой браузер (например, Edge или Firefox)."
    if "vimeo" in m and ("drm" in m or "not available" in m):
        return ("\nВсе потоки этого Vimeo-видео закрыты DRM-защитой и без входа не скачиваются. "
                "Выберите в поле «Cookies браузера» браузер, где вы залогинены на Vimeo, и повторите.")
    if "ip address is blocked" in m or "blocked from accessing" in m:
        return ("\nTikTok заблокировал доступ с вашего IP-адреса. Попробуйте позже, "
                "или выберите в поле «Cookies браузера» браузер с залогиненным TikTok.")
    if "unexpected response" in m and "tiktok" in m:
        return ("\nTikTok не отдал содержимое страницы (защита от ботов). Попробуйте ещё раз "
                "через минуту; при повторении выберите браузер с залогиненным TikTok в поле «Cookies».")
    if "dzen" in m:
        return ("\nДзен не отдал данные видео (защита от ботов или видео недоступно). "
                "Откройте ссылку в браузере — видео должно проигрываться. Если Дзен требует вход, "
                "выберите в поле «Cookies браузера» браузер, где вы залогинены в Яндекс, и повторите.")
    if "instagram" in m:
        if "rate-limit" in m or "rate limit" in m or "429" in m:
            return ("\nInstagram временно ограничил доступ с этого IP — слишком много анонимных "
                    "запросов. Подождите 10–15 минут и повторите, либо выберите в поле "
                    "«Cookies браузера» браузер, где вы залогинены в Instagram.")
        return ("\nInstagram не отдал это видео анонимно: оно требует входа или аккаунт закрытый. "
                "Откройте ссылку в браузере — если видео там проигрывается, выберите в поле "
                "«Cookies браузера» браузер, где вы залогинены в Instagram, и нажмите «Найти видео» "
                "ещё раз. Stories всегда доступны только после входа.")
    if "sign in" in m or "age" in m or "private" in m:
        return "\nВозможно, видео требует входа в аккаунт или имеет возрастное ограничение."
    if "unavailable" in m or "404" in m:
        return "\nВидео недоступно: проверьте ссылку."
    if "ffmpeg" in m:
        return "\nПроблема с ffmpeg — файл ffmpeg.exe должен лежать рядом с программой."
    return ""


# ------------------------------------------------------------------- GUI


def run_gui(test_hook=None):
    """Запускает окно. test_hook(root, app_instance) — для автотестов:
    окно создаётся без mainloop и закрывается после проверки."""
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    class App:
        def __init__(self, root):
            self.root = root
            self.busy = False
            self.cancel_flag = False
            self.options = []
            self.current_clients = None
            self.last_folder = None
            self._dl_is_mp3 = False
            self._last_progress = None
            self._video_title = ""
            self._video_duration = None
            self._can_continue = False
            self.playlist = None
            self._last_pl_dir = None
            self._last_out_dir = None
            self.stt_var = tk.BooleanVar(value=False)
            self.stt_model_var = tk.StringVar(value="GigaAM (русская SOTA)")
            self.stt_lang_var = tk.StringVar(value="Авто")
            self.tr_var = tk.BooleanVar(value=False)
            self.tr_lang_var = tk.StringVar(value="Русский")
            self._pass_visible = False
            self._dark_on = False
            self.proxy_enabled_var = tk.BooleanVar(value=False)
            self.proxy_ip_var = tk.StringVar()
            self.proxy_port_var = tk.StringVar()
            self.proxy_login_var = tk.StringVar()
            self.proxy_pass_var = tk.StringVar()
            self.style = ttk.Style(self.root)

            root.title(APP_TITLE)
            root.minsize(620, 650)
            icon = os.path.join(_bundled_dir(), "assets", "icon.ico")
            if os.path.isfile(icon):
                try:
                    root.iconbitmap(icon)
                except Exception:
                    pass

            pad = {"padx": 12, "pady": 4}
            frm = ttk.Frame(root, padding=12)
            frm.grid(row=0, column=0, sticky="nsew")
            root.columnconfigure(0, weight=1)
            root.rowconfigure(0, weight=1)

            # --- ссылка
            ttk.Label(frm, text="Ссылка на видео Youtube, VK, Rutube, OK, TikTok, Дзен, insta").grid(
                row=0, column=0, columnspan=3, sticky="w", **pad)
            self.url_var = tk.StringVar()
            self.url_entry = ttk.Entry(frm, textvariable=self.url_var)
            self.url_entry.grid(row=1, column=0, columnspan=3, sticky="ew", padx=12)
            self.url_entry.bind("<Return>", lambda e: self.fetch())

            row2 = ttk.Frame(frm)
            row2.grid(row=2, column=0, columnspan=3, sticky="ew", padx=12, pady=(4, 8))
            row2.columnconfigure(0, weight=1)
            ttk.Button(row2, text="Вставить из буфера", command=self.paste_url).grid(row=0, column=1)
            self.btn_clear = ttk.Button(row2, text="Очистить", command=self.clear_url)
            self.btn_clear.grid(row=0, column=2, padx=(8, 0))
            self.btn_fetch = ttk.Button(row2, text="Найти видео", command=self.fetch)
            self.btn_fetch.grid(row=0, column=3, padx=(8, 0))

            # --- качество
            ttk.Label(frm, text="Качество:").grid(row=3, column=0, sticky="w", **pad)
            self.quality_var = tk.StringVar()
            self.quality_cb = ttk.Combobox(frm, textvariable=self.quality_var, state="disabled", width=45)
            self.quality_cb.grid(row=4, column=0, columnspan=3, sticky="ew", padx=12)

            # --- плейлист (активен, когда найден плейлист)
            self.playlist_var = tk.BooleanVar(value=False)
            self.playlist_codec_var = tk.StringVar(value="Лучший из доступных")
            rowpl = ttk.Frame(frm)
            rowpl.grid(row=5, column=0, columnspan=3, sticky="w", padx=12, pady=(2, 0))
            self.playlist_check = ttk.Checkbutton(rowpl, text="Скачать весь плейлист",
                                                  variable=self.playlist_var, state="disabled",
                                                  command=self._playlist_toggled)
            self.playlist_check.grid(row=0, column=0, sticky="w")
            ttk.Label(rowpl, text="Формат:").grid(row=0, column=1, padx=(14, 4))
            self.playlist_codec_cb = ttk.Combobox(
                rowpl, textvariable=self.playlist_codec_var, state="disabled", width=24,
                values=["Лучший из доступных", "H.264 · .mp4", "VP9 · .webm"])
            self.playlist_codec_cb.grid(row=0, column=2)

            # --- тип загрузки (видео или MP3)
            ttk.Label(frm, text="Тип загрузки:").grid(row=6, column=0, sticky="w", **pad)
            row6 = ttk.Frame(frm)
            row6.grid(row=7, column=0, columnspan=3, sticky="ew", padx=12)
            self.mode_var = tk.StringVar(value="Видео (как есть)")
            self.mode_cb = ttk.Combobox(row6, textvariable=self.mode_var, state="readonly", width=20,
                                        values=["Видео (как есть)", "Только звук (MP3)"])
            self.mode_cb.grid(row=0, column=0)
            self.mode_cb.bind("<<ComboboxSelected>>", lambda e: self.on_mode_change())
            ttk.Label(row6, text="Битрейт MP3:").grid(row=0, column=1, padx=(16, 4))
            self.bitrate_var = tk.StringVar(value="320 кбит/с")
            self.bitrate_cb = ttk.Combobox(row6, textvariable=self.bitrate_var, state="disabled", width=12,
                                           values=["320 кбит/с", "256 кбит/с", "192 кбит/с",
                                                   "128 кбит/с", "96 кбит/с", "64 кбит/с"])
            self.bitrate_cb.grid(row=0, column=2)
            self.cover_var = tk.BooleanVar(value=True)
            self.cover_check = ttk.Checkbutton(row6, text="Обложка в MP3",
                                               variable=self.cover_var, state="disabled")
            self.cover_check.grid(row=0, column=3, padx=(16, 0))

            # --- фрагмент (необязательно)
            ttk.Label(frm, text="Фрагмент (необязательно, ЧЧ:ММ:СС):").grid(
                row=8, column=0, sticky="w", **pad)
            rowf = ttk.Frame(frm)
            rowf.grid(row=8, column=1, columnspan=2, sticky="w", **pad)
            ttk.Label(rowf, text="с").grid(row=0, column=0)
            self.frag_start_var = tk.StringVar()
            self.frag_start_entry = ttk.Entry(rowf, textvariable=self.frag_start_var, width=9)
            self.frag_start_entry.grid(row=0, column=1, padx=(2, 8))
            ttk.Label(rowf, text="по").grid(row=0, column=2)
            self.frag_end_var = tk.StringVar()
            self.frag_end_entry = ttk.Entry(rowf, textvariable=self.frag_end_var, width=9)
            self.frag_end_entry.grid(row=0, column=3, padx=(2, 8))
            self.frag_exact_var = tk.BooleanVar(value=False)
            self.frag_exact_cb = ttk.Checkbutton(rowf, text="точная подрезка",
                                                 variable=self.frag_exact_var)
            self.frag_exact_cb.grid(row=0, column=4)

            # --- cookies браузера (для видео, где YouTube требует проверку)
            ttk.Label(frm, text="Cookies браузера (если сайт требует вход или проверку «робот»):").grid(
                row=9, column=0, sticky="w", **pad)
            self.cookies_var = tk.StringVar(value="не использовать")
            self.cookies_cb = ttk.Combobox(frm, textvariable=self.cookies_var, state="readonly", width=30)
            self.cookies_cb.grid(row=10, column=0, columnspan=3, sticky="ew", padx=12)

            # --- расшифровка речи (необязательно) — TXT/RTF/HTML рядом
            srow = ttk.Frame(frm)
            srow.grid(row=11, column=0, columnspan=3, sticky="w", padx=12, pady=(2, 0))
            self.stt_check = ttk.Checkbutton(srow, text="Расшифровка речи",
                                             variable=self.stt_var,
                                             command=self._stt_toggled)
            self.stt_check.pack(side="left")
            ttk.Label(srow, text="Модель:").pack(side="left", padx=(14, 4))
            self.stt_model_cb = ttk.Combobox(
                srow, textvariable=self.stt_model_var, state="disabled", width=18,
                values=["GigaAM (русская SOTA)",
                        "Whisper Точная (в комплекте)",
                        "Whisper Обычная (142 МБ)",
                        "Whisper Быстрая (75 МБ)"])
            self.stt_model_cb.pack(side="left")
            ttk.Label(srow, text="Язык речи:").pack(side="left", padx=(14, 4))
            self.stt_lang_cb = ttk.Combobox(
                srow, textvariable=self.stt_lang_var, state="disabled", width=12,
                values=["Авто", "Русский", "Английский", "Китайский", "Японский"])
            self.stt_lang_cb.pack(side="left")

            # --- перевод речи (необязательно, только при расшифровке) —
            # три файла в подпапке «перевод»; перевод выполняется онлайн
            # (текст речи отправляется в сервис перевода)
            trow = ttk.Frame(frm)
            trow.grid(row=12, column=0, columnspan=3, sticky="w", padx=12, pady=(2, 0))
            self.tr_check = ttk.Checkbutton(trow, text="Перевод речи",
                                            variable=self.tr_var,
                                            command=self._tr_toggled)
            self.tr_check.pack(side="left")
            ttk.Label(trow, text="На язык:").pack(side="left", padx=(14, 4))
            self.tr_lang_cb = ttk.Combobox(
                trow, textvariable=self.tr_lang_var, state="disabled", width=12,
                values=list(_TR_LANGS.keys()))
            self.tr_lang_cb.pack(side="left")

            browser_labels = {"edge": "Edge", "chrome": "Chrome", "firefox": "Firefox",
                              "yandex": "Яндекс Браузер", "brave": "Brave",
                              "vivaldi": "Vivaldi", "opera": "Opera"}
            self.browser_map = {browser_labels[b]: b for b in detect_browsers() if b in browser_labels}
            self.cookies_cb.config(values=["не использовать"] + list(self.browser_map.keys()))

            # --- свой прокси (необязательно, SOCKS5) — всё в одной строке
            prow = ttk.Frame(frm)
            prow.grid(row=13, column=0, columnspan=3, sticky="w", padx=12, pady=(2, 0))
            ttk.Label(prow, text="Прокси:").pack(side="left")
            self.proxy_enabled_var = tk.BooleanVar(value=False)
            self.proxy_check = ttk.Checkbutton(prow, text="Использовать",
                                               variable=self.proxy_enabled_var,
                                               command=self._proxy_toggled)
            self.proxy_check.pack(side="left", padx=(8, 12))
            ttk.Label(prow, text="IP:").pack(side="left")
            self.proxy_ip_var = tk.StringVar()
            self.proxy_ip_entry = ttk.Entry(prow, textvariable=self.proxy_ip_var, width=13)
            self.proxy_ip_entry.pack(side="left", padx=(2, 8))
            ttk.Label(prow, text="Порт:").pack(side="left")
            self.proxy_port_var = tk.StringVar()
            self.proxy_port_entry = ttk.Entry(prow, textvariable=self.proxy_port_var, width=6)
            self.proxy_port_entry.pack(side="left", padx=(2, 8))
            ttk.Label(prow, text="Логин:").pack(side="left")
            self.proxy_login_var = tk.StringVar()
            self.proxy_login_entry = ttk.Entry(prow, textvariable=self.proxy_login_var, width=10)
            self.proxy_login_entry.pack(side="left", padx=(2, 8))
            ttk.Label(prow, text="Пароль:").pack(side="left")
            self.proxy_pass_var = tk.StringVar()
            self.proxy_pass_entry = ttk.Entry(prow, textvariable=self.proxy_pass_var,
                                              width=10, show="*")
            self.proxy_pass_entry.pack(side="left")
            self.proxy_eye_btn = tk.Button(prow, text="", width=22, height=22,
                                           command=self._toggle_pass_visibility,
                                           takefocus=0, relief="raised", bd=2,
                                           cursor="arrow")
            self.proxy_eye_btn.pack(side="left", padx=(4, 0))
            for w in (self.proxy_ip_entry, self.proxy_port_entry,
                      self.proxy_login_entry, self.proxy_pass_entry):
                w.config(state="disabled")
            self._update_eye_button()  # значок: приглушённый закрытый глаз

            # --- папка
            ttk.Label(frm, text="Папка для сохранения:").grid(row=14, column=0, sticky="w", **pad)
            row5 = ttk.Frame(frm)
            row5.grid(row=15, column=0, columnspan=3, sticky="ew", padx=12)
            row5.columnconfigure(0, weight=1)
            self.folder_var = tk.StringVar(value=os.path.join(os.path.expanduser("~"), "Downloads"))
            self.folder_entry = ttk.Entry(row5, textvariable=self.folder_var)
            self.folder_entry.grid(row=0, column=0, sticky="ew")
            ttk.Button(row5, text="Обзор…", command=self.pick_folder).grid(row=0, column=1, padx=(8, 0))

            # --- прогресс
            self.progress = ttk.Progressbar(frm, mode="determinate", maximum=1000)
            self.progress.grid(row=16, column=0, columnspan=3, sticky="ew", padx=12, pady=(14, 2))
            self.progress_label = tk.Label(frm, text="", anchor="w", fg="#555555")
            self.progress_label.grid(row=17, column=0, columnspan=3, sticky="ew", padx=12)

            # --- статус: поле фиксированной высоты с прокруткой — длинные
            # сообщения (пути файлов, ошибки) не растягивают окно
            self.status_var = tk.StringVar(value="Вставьте ссылку и нажмите «Найти видео».")
            sframe = ttk.Frame(frm)
            sframe.grid(row=18, column=0, columnspan=3, sticky="ew", padx=12,
                        pady=(4, 10))
            self.status_text = tk.Text(
                sframe, height=5, wrap="word", state="disabled", relief="flat",
                borderwidth=0, highlightthickness=0, padx=2, pady=2,
                font=("Segoe UI", 9))
            self.status_text.configure(yscrollcommand=self._status_scrolled)
            self.status_sb = ttk.Scrollbar(sframe, orient="vertical",
                                           command=self.status_text.yview)
            self.status_sb.pack(side="right", fill="y")
            self.status_text.pack(side="left", fill="both", expand=True)
            self._refresh_status_text()

            # --- кнопки
            row10 = ttk.Frame(frm)
            row10.grid(row=19, column=0, columnspan=3, pady=(4, 0))
            self.btn_download = ttk.Button(row10, text="Скачать", command=self.start_download, state="disabled")
            self.btn_download.grid(row=0, column=0, ipadx=20, padx=6)
            self.btn_cancel = ttk.Button(row10, text="Отмена", command=self.cancel, state="disabled")
            self.btn_cancel.grid(row=0, column=1, padx=6)
            self.btn_open = ttk.Button(row10, text="Открыть папку", command=self.open_folder, state="disabled")
            self.btn_open.grid(row=0, column=2, padx=6)
            self.btn_continue = ttk.Button(row10, text="Продолжить", command=self.continue_download,
                                           state="disabled")
            self.btn_continue.grid(row=0, column=3, padx=(6, 0))

            # --- тема
            theme_row = ttk.Frame(frm)
            theme_row.grid(row=20, column=0, columnspan=3, sticky="e", padx=12, pady=(6, 0))
            ttk.Label(theme_row, text="Тёмная тема:").grid(row=0, column=0)
            self.dark_var = tk.BooleanVar(value=False)
            ttk.Checkbutton(theme_row, variable=self.dark_var,
                            command=lambda: self._apply_theme(self.dark_var.get())).grid(
                row=0, column=1, padx=(6, 0))

            frm.columnconfigure(0, weight=1)

            # фокус сразу в поле ссылки: чтобы Ctrl+V работал без клика по полю
            self.url_entry.focus_set()

            # Ctrl+V/C/X/A — на любой раскладке. Реальное событие русской
            # раскладки выглядит как keycode=0, keysym='??', char='v'
            # (и Alt-бит в state!) — поэтому ловим ВСЕ клавиши (<Key>) и
            # распознаём ярлыки по keycode + char + keysym вместе.
            _install_cyrillic_shortcuts(self.root)
            for w in (self.url_entry, self.folder_entry, self.proxy_login_entry,
                      self.proxy_pass_entry):
                w.bind("<Key>", self._entry_shortcuts)
            self.root.bind("<Key>", self._layout_shortcuts)

            # светлая тема с первого кадра (тот же движок clam, что и в
            # тёмной — иначе размеры виджетов у системной «vista» другие
            # и при первом переключении всё съезжало)
            self._apply_theme(False)

            # при открытии: если в буфере обмена ссылка — сразу в поле
            self._autofill_from_clipboard()

        # -------------------------------------------------- вспомогательные

        def ui(self, fn):
            self.root.after(0, fn)

        def set_busy(self, busy):
            self.busy = busy
            state_fetch = "normal" if not busy else "disabled"
            self.btn_fetch.config(state=state_fetch)
            self.btn_clear.config(state=state_fetch)
            self.url_entry.config(state=state_fetch)
            self.btn_download.config(state="normal" if (not busy and self.options) else "disabled")
            self.btn_continue.config(state="normal" if (not busy and self._can_continue) else "disabled")
            self.btn_cancel.config(state="normal" if busy else "disabled")
            if not busy:
                self.progress.stop()

        def set_status(self, text):
            self.status_var.set(text)
            self._refresh_status_text()

        def _refresh_status_text(self):
            """Копирует сообщение в поле статуса (только чтение) — окно не
            растягивается, длинные сообщения прокручиваются."""
            self.status_text.config(state="normal")
            self.status_text.delete("1.0", "end")
            self.status_text.insert("1.0", self.status_var.get())
            self.status_text.config(state="disabled")
            self.status_text.see("1.0")

        def _status_scrolled(self, first, last):
            """Полоса прокрутки статуса показывается, только если текст
            не помещается в поле целиком."""
            if float(first) > 0 or float(last) < 1:
                self.status_sb.pack(side="right", fill="y")
            else:
                self.status_sb.pack_forget()

        def _set_dark_titlebar(self, dark):
            """Окрашивает заголовок окна через DWM (Windows 10 1809+)."""
            try:
                from ctypes import windll
                hwnd = windll.user32.GetParent(self.root.winfo_id())
                value = ctypes.c_int(1 if dark else 0)
                for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (19 — старые сборки)
                    if windll.dwmapi.DwmSetWindowAttribute(
                            hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                        break
            except Exception:
                pass

        def _apply_theme(self, dark):
            """Смена темы. Движок всегда clam — меняется только палитра
            (THEME_LIGHT/THEME_DARK). У виджетов обоих тем одни и те же
            метрики, поэтому при переключении ничего не сдвигается
            (раньше светлая была системной «vista» с другими отступами)."""
            self._dark_on = dark
            self._update_eye_button()
            self._set_dark_titlebar(dark)
            c = THEME_DARK if dark else THEME_LIGHT
            style = self.style
            if str(style.theme_use()) != "clam":
                style.theme_use("clam")
            # индикатор чекбоксов: свой элемент (заполненный квадратик
            # вместо крестика clam). Элементы ttk регистрируются в ТЕКУЩЕЙ
            # теме, поэтому создаются здесь — уже под clam, один раз.
            if not hasattr(self, "_check_layout_clam"):
                self._check_layout_clam = style.layout("TCheckbutton")
            if not getattr(self, "_check_elems_done", False):
                self._check_imgs = {}
                for name, is_dark in (("light", False), ("dark", True)):
                    imgs = _check_indicator_images(is_dark)
                    self._check_imgs[name] = imgs
                    elem = "Givideo.check.dark" if is_dark else "Givideo.check.light"
                    style.element_create(
                        elem, "image", imgs["off"],
                        ("selected disabled", imgs["on_dis"]),
                        ("disabled", imgs["off_dis"]),
                        ("selected", imgs["on"]))
                self._check_elems_done = True
            elem = "Givideo.check.dark" if dark else "Givideo.check.light"
            style.layout("TCheckbutton",
                         _subst_indicator(self._check_layout_clam, elem))
            style.configure(".", background=c["bg"], foreground=c["fg"],
                            fieldbackground=c["field_bg"])
            style.configure("TFrame", background=c["bg"])
            style.configure("TLabel", background=c["bg"], foreground=c["fg"])
            style.configure("TButton", background=c["button_bg"], foreground=c["button_fg"])
            style.map("TButton",
                      background=[("pressed", c["button_active"]),
                                  ("active", c["button_active"])],
                      foreground=[("disabled", "#888888")])
            style.configure("TEntry", fieldbackground=c["field_bg"], foreground=c["field_fg"])
            style.configure("TCombobox", fieldbackground=c["field_bg"],
                            foreground=c["field_fg"], background=c["button_bg"],
                            arrowcolor=c["fg"])
            style.map("TCombobox",
                      fieldbackground=[("readonly", c["field_bg"])],
                      foreground=[("readonly", c["field_fg"])])
            style.configure("TCheckbutton", background=c["bg"], foreground=c["fg"])
            style.map("TCheckbutton", background=[("active", c["bg"])])
            style.configure("Horizontal.TProgressbar", background=c["accent"],
                            troughcolor=c["trough"], bordercolor=c["bg"],
                            lightcolor=c["accent"], darkcolor=c["accent"])
            self.root.configure(bg=c["bg"])
            self.root.option_add("*TCombobox*Listbox.background", c["field_bg"])
            self.root.option_add("*TCombobox*Listbox.foreground", c["field_fg"])
            self.root.option_add("*TCombobox*Listbox.selectBackground", c["accent"])
            self.root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
            self.progress_label.config(bg=c["bg"], fg=c["muted"])
            self.status_text.config(bg=c["bg"], fg=c["status"],
                                    insertbackground=c["status"])

        def set_progress(self, got, total, speed, eta):
            self._last_progress = (got, total, speed, eta)
            if total:
                self.progress.config(mode="determinate", maximum=total, value=min(got, total))
                pct = min(int(got / total * 100), 100)
                extra = f" · {_fmt_speed(speed)}" if speed else ""
                eta_s = f" · осталось {_fmt_eta(eta)}" if eta is not None else ""
                self.progress_label.config(
                    text=f"{pct}/100 % · {_fmt_size(got)} / {_fmt_size(total)}{extra}{eta_s}")
            else:
                if str(self.progress.cget("mode")) != "indeterminate":
                    self.progress.config(mode="indeterminate")
                    self.progress.start(40)
                self.progress_label.config(text=f"Загружено {_fmt_size(got)}")

        def progress_reset(self):
            self.progress.config(mode="determinate", maximum=1000, value=0)
            self.progress_label.config(text="")

        # ------------------------------------------------------- действия

        def paste_url(self):
            try:
                self.url_var.set(self.root.clipboard_get().strip())
            except Exception:
                self.set_status("Буфер обмена пуст.")

        def clear_url(self):
            self.url_var.set("")
            self.url_entry.focus_set()

        def _toggle_pass_visibility(self):
            """«Глаз» у поля пароля: показывает/скрывает вводимые символы.
            Пока прокси выключен (поля неактивны) — ничего не делает."""
            if not self.proxy_enabled_var.get():
                return
            self._pass_visible = not getattr(self, "_pass_visible", False)
            self.proxy_pass_entry.config(show="" if self._pass_visible else "*")
            self._update_eye_button()

        def _eye_icons(self, dark):
            """Четыре значка глаза (открытый/закрытый × активный/приглушённый)
            под текущую тему — запечённые на цвет кнопки; рисуются один раз
            и кэшируются. Приглушённые — для выключенного прокси: Tk клеткует
            изображение на кнопке в состоянии disabled, поэтому вместо
            выключения кнопки значок просто бледнеет."""
            cache = getattr(self, "_eye_icon_cache", None)
            if cache and cache[0] == dark:
                return cache[1]
            color = "#e8e8e8" if dark else "#111111"
            bg = "#3f3f46" if dark else THEME_LIGHT["bg"]
            dim = _blend_hex(color, bg, 0.55)
            icons = {"open": _eye_icon_photo(True, color, bg),
                     "closed": _eye_icon_photo(False, color, bg),
                     "open_off": _eye_icon_photo(True, dim, bg),
                     "closed_off": _eye_icon_photo(False, dim, bg)}
            self._eye_icon_cache = (dark, icons)
            return icons

        def _update_eye_button(self):
            """Вид кнопки-«глаза»: открытый глаз, когда символы пароля
            показаны (кнопка немного вдавлена), закрытый — когда звёздочки.
            Прокси выключен — значок приглушённый, курсор стрелка (кнопка
            не отключается: Tk клеткует изображения на disabled-кнопках).
            Без цветовой подсветки."""
            dark = bool(getattr(self, "_dark_on", False))
            icons = self._eye_icons(dark)
            visible = bool(getattr(self, "_pass_visible", False))
            active = bool(self.proxy_enabled_var.get())
            if active:
                img = icons["open"] if visible else icons["closed"]
                relief = "sunken" if visible else "raised"
                cursor = "hand2"
            else:
                img = icons["open_off"] if visible else icons["closed_off"]
                relief = "raised"
                cursor = "arrow"
            try:
                # фон — только под тему (в тёмной кнопка тёмная), без подсветки
                bg = "#3f3f46" if dark else THEME_LIGHT["bg"]
                self.proxy_eye_btn.config(image=img, relief=relief, bg=bg,
                                          activebackground=bg, cursor=cursor)
            except Exception:
                pass

        def _proxy_toggled(self):
            """Чекбокс «Использовать» прокси: включает/гасит поля IP/Порт/Логин/Пароль.
            Кнопка-«глаз» не отключается (Tk клеткует изображения на
            disabled-кнопках) — вместо этого её значок приглушается."""
            st = "normal" if self.proxy_enabled_var.get() else "disabled"
            for w in (self.proxy_ip_entry, self.proxy_port_entry,
                      self.proxy_login_entry, self.proxy_pass_entry):
                w.config(state=st)
            self._update_eye_button()

        def _stt_toggled(self):
            """Чекбокс «Расшифровка речи»: выбор модели и языка активен
            только при включённой галочке; «Перевод речи» существует
            только вместе с расшифровкой."""
            st = "readonly" if self.stt_var.get() else "disabled"
            self.stt_model_cb.config(state=st)
            self.stt_lang_cb.config(state=st)
            if not self.stt_var.get():
                # без расшифровки переводить нечего
                self.tr_var.set(False)
            self._tr_toggled()

        def _tr_toggled(self):
            """Чекбокс «Перевод речи» доступен только при включённой
            расшифровке; выбор целевого языка — только при переводе."""
            tr_ok = self.stt_var.get() and self.tr_var.get()
            self.tr_check.config(
                state="normal" if self.stt_var.get() else "disabled")
            self.tr_lang_cb.config(
                state="readonly" if tr_ok else "disabled")

        def _tr_lang_key(self):
            """Код целевого языка перевода из выпадающего списка.
            По умолчанию «Русский»."""
            return _TR_LANGS.get(self.tr_lang_var.get(), "ru")

        def _stt_model_key(self):
            """Ключ модели из выпадающего списка: gigaam (по умолчанию)
            или размер whisper (small/base/fast)."""
            return {"GigaAM (русская SOTA)": "gigaam",
                    "Whisper Точная (в комплекте)": "small",
                    "Whisper Обычная (142 МБ)": "base",
                    "Whisper Быстрая (75 МБ)": "fast"}.get(
                self.stt_model_var.get(), "gigaam")

        def _stt_lang_key(self):
            """Ключ языка речи из выпадающего списка (auto/ru/en/zh/ja).
            По умолчанию «Авто» — язык определяется по самим записям."""
            return {"Авто": "auto", "Русский": "ru", "Английский": "en",
                    "Китайский": "zh", "Японский": "ja"}.get(
                self.stt_lang_var.get(), "auto")

        def _stt_for_media(self, path, model_key, url="", lang_key="auto",
                           tr_on=False, tr_lang="ru"):
            """Расшифровка в рабочем потоке программы: модель скачивается
            с процентами (со защитой от остановки сети), ход распознавания
            виден в статусе, «Отмена» останавливает в любой момент.
            Язык речи: auto (определяется сама), ru/en/zh/ja.
            При tr_on — перевод расшифровки онлайн на tr_lang в подпапку
            «перевод» (три файла). Возвращает (путь TXT, путь HTML, путь
            RTF, (перевод txt, rtf, html) или None) или None."""
            model_size = _STT_MODEL_SIZES.get(model_key, "small")
            lang_code = _STT_LANG_CODES.get(lang_key)
            out_d = os.path.dirname(path) or "."
            base = _fit_name(_safe_filename(self._video_title), out_d,
                             reserve=30) + " (расшифровка)"
            txt = os.path.join(out_d, _unique_base(out_d, base, "txt") + ".txt")
            rtf = os.path.join(out_d, _unique_base(out_d, base, "rtf") + ".rtf")
            html = os.path.join(out_d, _unique_base(out_d, base, "html") + ".html")

            state = {"t": 0.0}

            def show(text, force=False):
                now = time.time()
                if force or now - state["t"] > 2.5:
                    state["t"] = now
                    _stt_log(text)
                    self.ui(lambda m=text: self.set_status(m))

            def fail(why):
                _stt_log("не удалось: " + why)
                self._stt_error = why
                show("Расшифровка речи не удалась — медиафайл сохранён.", True)
                return None

            self._stt_error = ""
            _stt_log("начало: %s | модель %s" % (path, model_size))

            # гибрид движков: GigaAM — по умолчанию (русский SOTA + 20
            # языков, быстрее на CPU); whisper — для Китая/Японии (в
            # GigaAM этих языков нет) и для whisper-моделей
            engine = "whisper"
            if model_key == "gigaam":
                if lang_key in ("zh", "ja"):
                    show("Китайский/японский — использую Whisper Точная.",
                         True)
                else:
                    engine = "gigaam"

            # модель whisper-small поставляется вместе с программой (папка
            # models рядом с givideo.exe) — загрузка без сети; tiny/base
            # качаются в кэш HuggingFace при первом использовании (с
            # watchdog при скачивании и офлайн-режимом для кэша);
            # для движка GigaAM этот шаг пропускается целиком
            if engine == "whisper" and _stt_local_model_dir(model_size):
                show("Расшифровка речи: модель уже в комплекте…", True)
                _stt_log("модель из поставки")
            elif engine == "whisper" and _stt_model_cached(model_size):
                _stt_offline()
                show("Расшифровка речи: модель готова (офлайн)…", True)
            else:
                show("Расшифровка речи: загружаю модель распознавания…", True)

                # скачивание модели в отдельном потоке: если сеть
                # остановилась (данные перестали поступать), watchdog
                # возвращает понятную ошибку вместо вечного зависания
                dl = {"pct": -1, "t": time.time(), "err": None, "done": False}

                def _dl_worker():
                    def on_progress(pct):
                        dl["pct"] = pct
                        dl["t"] = time.time()
                    try:
                        _download_model_with_progress(model_size, on_progress)
                        dl["done"] = True
                    except Exception as e:
                        dl["err"] = str(e)[:200]

                threading.Thread(target=_dl_worker, daemon=True).start()
                while not dl["done"]:
                    if self.cancel_flag:
                        _stt_log("отмена при скачивании модели")
                        show("Расшифровка отменена — медиафайл сохранён.", True)
                        return None
                    if time.time() - dl["t"] > 120:
                        _stt_log("скачивание модели остановилось (нет данных 120 с)")
                        return fail("загрузка модели остановилась")
                    if dl["pct"] >= 0:
                        show("Скачиваю модель распознавания: %d%%…" % dl["pct"])
                    else:
                        show("Расшифровка речи: загружаю модель распознавания…")
                    time.sleep(0.3)
                if dl["err"]:
                    _stt_log("ошибка скачивания: " + dl["err"])
                    return fail("загрузка модели")
                _stt_log("модель скачана")
                _stt_offline()

            show("Расшифровка речи: распознаю…", True)
            if engine == "whisper":
                model = _stt_get_model(model_size)

            # «пульс»: пока идут вычисления (декодирование, VAD, выравни-
            # вание слов — паузы между сегментами бывают длинными), статус
            # обновляется каждые 2.5 с — окно не выглядит зависшим
            t_start = time.time()
            hb = threading.Event()

            def heartbeat():
                while not hb.wait(2.5):
                    show("Расшифровка речи: идёт… (прошло %d с)"
                         % int(time.time() - t_start), True)

            threading.Thread(target=heartbeat, daemon=True).start()

            gig_ok = False
            if engine == "gigaam":
                # GigaAM: транскрипция целиком (≤30 с) или нарезка через
                # родной VAD (transcribe_longform) — с метками слов
                gig_words = self._stt_gigaam(path, show)
                if gig_words is None:
                    if self.cancel_flag:
                        hb.set()
                        _stt_log("отмена при распознавании")
                        show("Расшифровка отменена — медиафайл сохранён.",
                             True)
                        return None
                    # GigaAM не удался (нехватка памяти, сеть…) — откат
                    # на Whisper Точная, она в комплекте
                    reason = self._stt_error or "сбой"
                    if "not enough memory" in reason.lower():
                        reason = "не хватило памяти"
                    _stt_log("gigaam fallback → whisper: %s" % reason)
                    show("GigaAM не удалась (%s) — использую Whisper Точная."
                         % reason[:80], True)
                elif not gig_words:
                    hb.set()
                    _stt_log("gigaam: речь не распознана")
                    show("Речь не распознана — в ролике нет различимой речи.",
                         True)
                    return None
                elif self.cancel_flag:
                    hb.set()
                    _stt_log("отмена при распознавании")
                    show("Расшифровка отменена — медиафайл сохранён.", True)
                    return None
                else:
                    gig_ok = True
                    words = gig_words
                    final_lang = ""
                    sep = " "
            if not gig_ok:
                # Whisper: две попытки — сначала с фильтром тишины
                # (отсекает музыку), если он отфильтровал ВСЮ речь
                # (бывает на стихах под музыку) — повтор без фильтра
                model = _stt_get_model(model_size)
                words = []
                for vad in (True, False):
                    if self.cancel_flag:
                        break
                    try:
                        opts = dict(word_timestamps=True, vad_filter=vad)
                        if lang_code:
                            opts["language"] = lang_code
                        segments, info = model.transcribe(path, **opts)
                        lang_shown = False
                        for seg in segments:
                            if self.cancel_flag:
                                break
                            if not lang_shown:
                                # язык определяется при первом сегменте
                                lang_shown = True
                                det = getattr(info, "language", "") or "?"
                                prob = getattr(info, "language_probability",
                                               0.0)
                                _stt_log("язык: %s (%.2f)" % (det, prob))
                                if not lang_code and det in _STT_LANG_NAMES:
                                    show("Расшифровка речи: язык — %s" %
                                         _STT_LANG_NAMES[det], True)
                            for w in seg.words or []:
                                words.append((w.start, w.end, w.word))
                            show("Расшифровка речи: %s / %s…" % (
                                _fmt_stt_time(seg.end or 0),
                                _fmt_stt_time(info.duration or 0)))
                    except Exception as e:
                        # сбой попытки не роняет расшифровку: вторая попытка
                        # (без VAD) не требует модели фильтра тишины
                        _stt_log("ошибка transcribe (vad=%s): %s"
                                 % (vad, str(e)[:200]))
                        continue
                    _stt_log("vad=%s: слов %d" % (vad, len(words)))
                    if words:
                        break
                    if self.cancel_flag:
                        break
                    show("Расшифровка речи: проверяю без фильтра тишины…",
                         True)
                hb.set()
                if self.cancel_flag:
                    _stt_log("отмена при распознавании")
                    show("Расшифровка отменена — медиафайл сохранён.", True)
                    return None
                if not words:
                    # пустой файл не создаём — объясняем пользователю
                    show("Речь не распознана — в ролике нет различимой речи "
                         "(или она заглушена музыкой).", True)
                    _stt_log("речь не распознана")
                    return None
                # язык для сборки текста: явный выбор или определённый
                # самой моделью (info.language); в языках без пробелов
                # (китайский, японский) слова склеиваются вплотную
                final_lang = lang_code or getattr(info, "language", "") or ""
                sep = "" if final_lang in _STT_NO_SPACE_LANGS else " "
            _stt_log("распознано слов: %d" % len(words))
            buckets = _stt_buckets(words, sep)  # для HTML: окна по 10 секунд
            text = sep.join(t for _s, t in buckets)  # в TXT — без таймкодов
            try:
                _write_transcript_txt(txt, url, text)
                _write_transcript_rtf(rtf, url, text)
                _write_transcript_html(html, buckets, os.path.basename(path),
                                       self._video_title, url)
            except Exception as e:
                _stt_log("ошибка записи файлов: " + str(e)[:200])
                return fail("запись файлов")
            _stt_log("готово: " + txt)

            # --- перевод речи (v5.0 beta): онлайн, три файла в подпапке
            self._tr_failed_note = ""
            tr_paths = None
            if tr_on:
                tr_paths = self._translate_transcript(
                    buckets, out_d, os.path.basename(path),
                    final_lang, tr_lang, url, show)
            return txt, html, rtf, tr_paths

        def _stt_gigaam(self, path, show):
            """Распознавание GigaAM Multilingual-v2 в ОТДЕЛЬНОМ процессе
            (--stt-worker): torch и модель занимают ОЗУ только в ребёнке
            и полностью освобождаются при выходе — основной процесс
            остаётся лёгким, и Whisper-фолбэк не страдает от нехватки
            памяти. Отмена — мгновенная (terminate процесса).
            Возвращает список слов [(start, end, текст)] или None
            (причина — self._stt_error)."""
            import json as _json
            try:
                model_path = _gigaam_bundled_ckpt() or \
                    _download_gigaam_ckpt(show)
            except Exception as e:
                self._stt_error = str(e)[:200]
                _stt_log("ошибка скачивания gigaam: %s" % self._stt_error)
                show("Расшифровка речи не удалась — медиафайл сохранён.",
                     True)
                return None

            tdir = tempfile.mkdtemp(prefix="givideo_gigaam_")
            task_path = os.path.join(tdir, "task.json")
            res_path = task_path + ".result"
            try:
                with open(task_path, "w", encoding="utf-8") as f:
                    _json.dump({"audio": os.path.abspath(path),
                                "ckpt": model_path}, f, ensure_ascii=False)

                show("Распознавание речи: GigaAM (отдельный процесс)…", True)
                env = os.environ.copy()
                extra = os.path.dirname(sys.executable)
                env["PATH"] = (os.path.join(extra, "_internal")
                               + os.pathsep + extra + os.pathsep
                               + env.get("PATH", ""))
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                proc = subprocess.Popen(
                    [sys.executable, "--stt-worker", task_path],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=flags, env=env, cwd=tdir)
                while proc.poll() is None:
                    if self.cancel_flag:
                        proc.kill()
                        _stt_log("gigaam: отменено (процесс завершён)")
                        show("Расшифровка отменена — медиафайл сохранён.",
                             True)
                        return None
                    time.sleep(0.5)
                if not os.path.isfile(res_path):
                    self._stt_error = ("воркер GigaAM завершился без "
                                       "результата (код %s)" % proc.poll())
                    _stt_log("ошибка gigaam: %s" % self._stt_error)
                    show("Расшифровка речи не удалась — медиафайл сохранён.",
                         True)
                    return None
                with open(res_path, encoding="utf-8") as f:
                    res = _json.load(f)
                if res.get("error"):
                    self._stt_error = str(res["error"])[:200]
                    _stt_log("ошибка gigaam (воркер): %s" % self._stt_error)
                    show("Расшифровка речи не удалась — медиафайл сохранён.",
                         True)
                    return None
                words = [(w[0], w[1], w[2])
                         for w in (res.get("words") or []) if w[2]]
                _stt_log("gigaam: слов %d" % len(words))
                return words
            except Exception as e:
                self._stt_error = str(e)[:200]
                _stt_log("ошибка gigaam: %s" % self._stt_error)
                show("Расшифровка речи не удалась — медиафайл сохранён.",
                     True)
                return None
            finally:
                shutil.rmtree(tdir, ignore_errors=True)

        def _translate_transcript(self, buckets, out_d, media_name,
                                  src_lang, tgt_code, url, show):
            """Переводит расшифровку онлайн и записывает три файла
            («перевод на …») в подпапку «перевод» рядом с расшифровкой.
            Отрезки по 10 секунд переводятся каждый отдельно — тогда в
            HTML-переводе текст на языке перевода, а таймкоды те же.
            Возвращает (txt, rtf, html) или None; причина — в
            self._tr_failed_note."""
            tgt_name = next((lbl for lbl, code in _TR_LANGS.items()
                             if code == tgt_code), tgt_code)
            if src_lang and src_lang == tgt_code:
                self._tr_failed_note = ("Перевод не нужен: речь уже на "
                                        "языке «%s»." % tgt_name)
                show(self._tr_failed_note, True)
                return None
            tr_d = os.path.join(out_d, "перевод")
            try:
                os.makedirs(tr_d, exist_ok=True)
            except Exception as e:
                self._tr_failed_note = ("не удалось создать папку "
                                        "«перевод»: %s" % str(e)[:120])
                show("Перевод не удался — расшифровка сохранена.", True)
                return None
            src = src_lang if src_lang in _TR_LANGS.values() else "auto"
            show("Перевод речи: перевод на %s (онлайн)…" % tgt_name, True)
            tr_buckets = []
            n = len(buckets)
            try:
                for i, (sec, btext) in enumerate(buckets, 1):
                    tr_buckets.append(
                        (sec, _tr_google(btext, tgt_code, src=src,
                                         cancel=lambda: self.cancel_flag,
                                         log=lambda m: show("Перевод речи: %s"
                                                            % m))))
                    show("Перевод речи: %d из %d…" % (i, n))
            except yt_dlp.utils.DownloadCancelled:
                self._tr_failed_note = "Перевод отменён."
                show("Перевод отменён — расшифровка сохранена.", True)
                return None
            except Exception as e:
                self._tr_failed_note = ("Перевод не удался: %s" % str(e)[:160])
                show("Перевод не удался — расшифровка сохранена.", True)
                return None
            sep = "" if src_lang in _STT_NO_SPACE_LANGS else " "
            tr_text = sep.join(t for _s, t in tr_buckets)
            tr_base = (_fit_name(_safe_filename(self._video_title), tr_d,
                                 reserve=30)
                       + " (перевод на %s)" % tgt_name)
            tr_txt = os.path.join(tr_d, _unique_base(tr_d, tr_base,
                                                     "txt") + ".txt")
            tr_rtf = os.path.join(tr_d, _unique_base(tr_d, tr_base,
                                                     "rtf") + ".rtf")
            tr_html = os.path.join(tr_d, _unique_base(tr_d, tr_base,
                                                      "html") + ".html")
            try:
                _write_transcript_txt(tr_txt, url, tr_text)
                _write_transcript_rtf(tr_rtf, url, tr_text)
                _write_transcript_html(
                    tr_html, tr_buckets, media_name,
                    "%s — перевод (%s)" % (self._video_title, tgt_name),
                    url, up=True)
            except Exception as e:
                self._tr_failed_note = ("не удалось записать перевод: "
                                        "%s" % str(e)[:120])
                show("Перевод не удался — расшифровка сохранена.", True)
                return None
            _stt_log("перевод готов: " + tr_txt)
            return tr_txt, tr_rtf, tr_html

        def _playlist_toggled(self):
            """Галочка «Скачать весь плейлист»: при включении гасим поля
            фрагмента — он применяется только к одиночному видео."""
            pl = bool(self.playlist and self.playlist_var.get())
            st = "disabled" if pl else "normal"
            self.frag_start_entry.config(state=st)
            self.frag_end_entry.config(state=st)
            self.frag_exact_cb.config(state=st)
            self._update_codec_cb_state()

        def _update_codec_cb_state(self):
            """Выбор формата плейлиста активен только при включённой галочке
            «весь плейлист» и видеорежиме (для MP3 кодек не важен)."""
            pl = bool(self.playlist and self.playlist_var.get())
            mp3 = self._is_mp3_mode()
            self.playlist_codec_cb.config(
                state="readonly" if (pl and not mp3) else "disabled")

        def _playlist_codec_key(self):
            """Ключ кодека из выпадающего списка формата плейлиста."""
            return {"H.264 · .mp4": "h264", "VP9 · .webm": "vp9"}.get(
                self.playlist_codec_var.get())

        def _playlist_format_selector(self, height, codec):
            """Универсальный селектор формата для видео плейлиста (без
            format_id). codec: None — любой кодек; 'h264'/'vp9' — предпочтение
            кодека с фолбэком на лучший доступный (у части видео/высот
            выбранного кодека может не быть)."""
            h_part = f"[height<={height}]" if height else ""
            if codec == "h264":
                return (f"bestvideo[vcodec^=avc1]{h_part}+bestaudio[acodec^=mp4a]/"
                        f"bestvideo[vcodec^=avc1]{h_part}+bestaudio/"
                        f"bestvideo{h_part}+bestaudio/best{h_part}")
            if codec == "vp9":
                return (f"bestvideo[vcodec^=vp09]{h_part}+bestaudio[acodec^=opus]/"
                        f"bestvideo[vcodec^=vp09]{h_part}+bestaudio/"
                        f"bestvideo{h_part}+bestaudio/best{h_part}")
            return f"bestvideo{h_part}+bestaudio/best{h_part}"

        def continue_download(self):
            """«Продолжить» после ошибки/отмены: повторный запуск загрузки —
            yt-dlp докачает с места остановки (.part сохраняется)."""
            self.start_download()

        def _autofill_from_clipboard(self):
            """При открытии программы: если в буфере обмена уже ссылка —
            подставляем её в поле (произвольный текст не трогаем)."""
            try:
                clip = (self.root.clipboard_get() or "").strip()
            except Exception:
                return
            if (clip and "\n" not in clip and len(clip) <= 2000
                    and clip.lower().startswith(("http://", "https://", "www."))):
                self.url_var.set(clip)
                self.set_status("В буфере обмена найдена ссылка — она уже в поле. "
                                "Нажмите «Найти видео».")

        def _global_paste(self, event=None):
            """Ctrl+V, когда фокус не в текстовом поле (кнопка, окно),
            вставляет ссылку в поле адреса — как «Вставить из буфера»."""
            w = self.root.focus_get()
            if w is not None and w.winfo_class() in ("Entry", "Text", "TEntry"):
                return None  # текстовое поле обработает вставку само
            try:
                text = self.root.clipboard_get().strip()
            except Exception:
                return None
            if text:
                self.url_var.set(text)
            return None

        def _paste_text(self, w):
            try:
                text = self.root.clipboard_get()
            except Exception:
                return
            if not text:
                return
            try:
                if w.selection_present():
                    w.delete("sel.first", "sel.last")
            except Exception:
                pass
            w.insert(w.index("insert"), text)
            w.icursor("end")

        def _entry_shortcuts(self, event):
            """Ctrl+V/C/X/A в полях ввода — по keycode + char + keysym
            вместе: событие русской раскладки несёт keycode=0,
            keysym='??', char='v', и обычные бинды его не матчат."""
            if not (event.state & 0x0004):  # нужен Ctrl
                return None
            w = event.widget
            key = getattr(event, "keycode", 0) or 0
            keysym = (getattr(event, "keysym", "") or "").lower()
            ch = getattr(event, "char", "") or ""
            paste = key == 0x56 or ch in ("v", "V", "\x16") or \
                keysym in ("v", "cyrillic_em")
            cut = key == 0x58 or ch in ("x", "X", "\x18") or \
                keysym in ("x", "cyrillic_che")
            copy = key == 0x43 or ch in ("c", "C", "\x03") or \
                keysym in ("c", "cyrillic_es")
            allsel = key == 0x41 or ch in ("a", "A", "\x01") or \
                keysym in ("a", "cyrillic_ef")
            if paste:
                self._paste_text(w)
                return "break"
            if cut:
                try:
                    sel = w.selection_get()
                    self.root.clipboard_clear()
                    self.root.clipboard_append(sel)
                    w.delete("sel.first", "sel.last")
                except Exception:
                    pass
                return "break"
            if copy:
                try:
                    sel = w.selection_get()
                    self.root.clipboard_clear()
                    self.root.clipboard_append(sel)
                except Exception:
                    pass
                return "break"
            if allsel:
                try:
                    w.selection_range(0, "end")
                    w.icursor("end")
                except Exception:
                    pass
                return "break"
            return None

        def _layout_shortcuts(self, event):
            """Ctrl+V, когда фокус не в текстовом поле: вставляем ссылку."""
            if not (event.state & 0x0004):  # нужен Ctrl
                return None
            key = getattr(event, "keycode", 0) or 0
            keysym = (getattr(event, "keysym", "") or "").lower()
            ch = getattr(event, "char", "") or ""
            ok = key == 0x56 or ch in ("v", "V", "\x16") or \
                keysym in ("v", "cyrillic_em")
            if not ok:
                return None
            self._global_paste()
            return "break"

        def pick_folder(self):
            d = filedialog.askdirectory(initialdir=self.folder_var.get() or os.path.expanduser("~"))
            if d:
                self.folder_var.set(os.path.normpath(d))

        def open_folder(self):
            # при расшифровке ролик лежит в своей подпапке — открываем её
            d = (self._last_out_dir if self._last_out_dir
                 and os.path.isdir(self._last_out_dir) else self.folder_var.get())
            if d and os.path.isdir(d):
                os.startfile(d)

        def _selected_browser(self):
            return self.browser_map.get(self.cookies_var.get())

        def _is_mp3_mode(self):
            return self.mode_var.get().startswith("Только звук")

        def _mp3_bitrate(self):
            return self.bitrate_var.get().split()[0]  # "320" из "320 кбит/с"

        def on_mode_change(self):
            mp3 = self._is_mp3_mode()
            self.bitrate_cb.config(state="readonly" if mp3 else "disabled")
            self.cover_check.config(state="normal" if mp3 else "disabled")
            self.quality_cb.config(state="disabled" if mp3 else
                                   ("readonly" if self.options else "disabled"))
            self._update_codec_cb_state()

        def fetch(self):
            if self.busy or yt_dlp is None:
                if yt_dlp is None:
                    self.set_status("Ошибка: модуль yt-dlp не найден.")
                return
            url = _normalize_url(self.url_var.get().strip())
            if not url:
                self.set_status("Сначала вставьте ссылку на видео.")
                return
            self.set_busy(True)
            self.options = []
            self.current_clients = None
            self.quality_cb.config(state="disabled")
            self.quality_var.set("")
            self.progress_reset()
            self.set_status("Получаю информацию о видео…")
            threading.Thread(target=self._worker_fetch, args=(url, self._selected_browser()),
                             daemon=True).start()

        def _worker_fetch(self, url, cookies):
            def warn_cb(text):
                self.ui(lambda: self.set_status(text))

            active_proxy, proxy_err = _build_proxy_url(
                self.proxy_enabled_var.get(), self.proxy_ip_var.get(),
                self.proxy_port_var.get(), self.proxy_login_var.get(),
                self.proxy_pass_var.get())
            if proxy_err:
                self.ui(lambda: self._fetch_failed(proxy_err))
                return

            try:
                info, clients, playlist = fetch_info(url, cookies_browser=cookies,
                                                     warn=warn_cb, proxy=active_proxy)
            except yt_dlp.utils.YoutubeDLError as e:
                msg = str(e)
                self.ui(lambda: self._fetch_failed(msg))
                return
            except Exception:
                self.ui(lambda: self._fetch_failed(traceback.format_exc(limit=3)))
                return
            if playlist:
                options = _generic_quality_options(info)
            else:
                options = build_quality_options(info)
            title = info.get("title") or "без названия"
            dur = _fmt_duration(info.get("duration"))
            duration = info.get("duration")
            self.ui(lambda: self._fetch_done(options, title, dur, clients, duration, playlist))

        def _fetch_failed(self, msg):
            # сбрасываем варианты качества, чтобы «Скачать» не оставалась
            # активной для новой ссылки со старыми форматами
            self.options = []
            self.current_clients = None
            self._can_continue = False
            self.playlist = None
            self.playlist_check.config(state="disabled", text="Скачать весь плейлист")
            self.playlist_var.set(False)
            self.set_busy(False)
            self.set_status(f"Ошибка:{error_hint(msg)}\n{msg[:300]}")

        def _fetch_done(self, options, title, dur, clients, duration=None, playlist=None):
            # сначала заполняем варианты качества — set_busy(False) активирует
            # кнопку «Скачать», только если список непустой
            self.options = options
            self.current_clients = clients
            self._video_title = title or ""
            self._video_duration = duration
            self.playlist = playlist
            self.set_busy(False)
            labels = [o["label"] for o in options]
            self.quality_cb.config(values=labels,
                                   state="disabled" if self._is_mp3_mode() else "readonly")
            self.quality_var.set(labels[0])
            if playlist:
                n = len(playlist["entries"])
                self.playlist_check.config(state="normal",
                                           text=f"Скачать весь плейлист ({n} видео)")
                self.playlist_var.set(False)
                self._playlist_toggled()
                prefix = f"Найден плейлист «{playlist['title']}»: {n} видео. "
            else:
                self.playlist_check.config(state="disabled", text="Скачать весь плейлист")
                self.playlist_var.set(False)
                self._playlist_toggled()
                prefix = "Найдено: "
            via = f" (использован клиент YouTube: {clients[0]})" if clients else ""
            if playlist:
                self.set_status(f"{prefix}Выберите качество, при желании отметьте"
                                f" «Скачать весь плейлист» и нажмите «Скачать».{via}")
            else:
                self.set_status(f"{prefix}«{title}»" +
                                (f" (длительность {dur})" if dur else "") +
                                f".{via} Выберите качество и нажмите «Скачать».")

        def cancel(self):
            self.cancel_flag = True
            self.set_status("Отмена…")

        def start_download(self):
            if self.busy:
                return
            url = _normalize_url(self.url_var.get().strip())
            folder = self.folder_var.get().strip()
            label = self.quality_var.get()
            if not url:
                self.set_status("Нет ссылки.")
                return
            if not os.path.isdir(folder):
                self.set_status("Папка для сохранения не существует — выберите другую.")
                return
            # --- весь плейлист
            if self.playlist and self.playlist_var.get():
                if self.frag_start_var.get().strip() or self.frag_end_var.get().strip():
                    self.set_status("Фрагмент применяется только к одному видео — "
                                    "снимите «Скачать весь плейлист».")
                    return
                active_proxy, proxy_err = _build_proxy_url(
                    self.proxy_enabled_var.get(), self.proxy_ip_var.get(),
                    self.proxy_port_var.get(), self.proxy_login_var.get(),
                    self.proxy_pass_var.get())
                if proxy_err:
                    self.set_status(proxy_err)
                    return
                opt = next((o for o in self.options if o["label"] == label), self.options[0])
                mp3 = self._is_mp3_mode()
                bitrate = self._mp3_bitrate() if mp3 else ""
                n = len(self.playlist["entries"])
                codec = self._playlist_codec_key()
                # докачка после сбоя — в ту же подпапку; новая загрузка —
                # свободная подпапка («Название-2», «Название-3»…)
                pl_dir = _playlist_target_dir(folder, self.playlist,
                                              self._can_continue, self._last_pl_dir)
                os.makedirs(pl_dir, exist_ok=True)
                self._last_pl_dir = pl_dir
                self.cancel_flag = False
                self._dl_is_mp3 = mp3
                self._can_continue = False
                self.set_busy(True)
                self.progress_reset()
                self.btn_open.config(state="disabled")
                self.set_status(f"Загрузка плейлиста ({n} видео, {label})…")
                threading.Thread(target=self._worker_playlist,
                                 args=(self.playlist, opt, pl_dir,
                                       self._selected_browser(), mp3, bitrate, codec,
                                       active_proxy, bool(self.stt_var.get()),
                                       self._stt_model_key(),
                                       self._stt_lang_key(),
                                       bool(self.tr_var.get()),
                                       self._tr_lang_key()),
                                 daemon=True).start()
                return
            opt = next((o for o in self.options if o["label"] == label), self.options[0])
            mp3 = self._is_mp3_mode()
            bitrate = self._mp3_bitrate() if mp3 else ""
            embed_cover = bool(self.cover_var.get()) if mp3 else False
            what = f"MP3 {bitrate} кбит/с" if mp3 else label
            # фрагмент (необязательно): границы в секундах
            frag = None
            fs = self.frag_start_var.get().strip()
            fe = self.frag_end_var.get().strip()
            if fs or fe:
                start = _parse_timecode(fs) if fs else 0.0
                end = _parse_timecode(fe) if fe else None
                if fs and start is None:
                    self.set_status("Неверный формат времени начала. Примеры: 01:02:30 или 95.")
                    return
                if fe and end is None:
                    self.set_status("Неверный формат времени конца. Примеры: 01:05:00 или 130.")
                    return
                dur = self._video_duration
                if dur and start >= dur:
                    self.set_status(f"Начало фрагмента за пределами ролика "
                                    f"(длительность {_fmt_duration(dur)}).")
                    return
                if end is not None and start >= end:
                    self.set_status("Начало фрагмента должно быть меньше конца.")
                    return
                frag = (start, end, bool(self.frag_exact_var.get()))
            active_proxy, proxy_err = _build_proxy_url(
                self.proxy_enabled_var.get(), self.proxy_ip_var.get(),
                self.proxy_port_var.get(), self.proxy_login_var.get(),
                self.proxy_pass_var.get())
            if proxy_err:
                self.set_status(proxy_err)
                return
            # уникальное имя: не трогаем уже скачанные файлы — « (1)», « (2)»…
            ext = "mp3" if mp3 else (opt.get("container") or None)
            stt_on = bool(self.stt_var.get())
            stt_model = self._stt_model_key()
            stt_lang = self._stt_lang_key()
            tr_on = bool(stt_on and self.tr_var.get())
            tr_lang = self._tr_lang_key()
            if stt_on:
                # расшифровка: каждое видео — в своей подпапке, рядом TXT.
                # докачка после сбоя — в той же подпапке; новая загрузка —
                # свободная подпапка («Название-2», «Название-3»…).
                # Подпапка названа по ролику, и файл тоже по ролику —
                # длинное название кроется по бюджету пути, чтобы путь
                # с суффиксами yt-dlp (.формат-id.part-FragN.part) не
                # уперся в лимит Windows 260 (см. _fit_name)
                if self._can_continue and self._last_out_dir \
                        and os.path.isdir(self._last_out_dir):
                    out_dir = self._last_out_dir
                    out_base = _fit_name(_safe_filename(self._video_title),
                                         out_dir)
                else:
                    out_dir = _unique_dir(os.path.join(
                        folder,
                        _safe_filename(self._video_title,
                                       max_len=_dir_name_cap(folder))))
                    os.makedirs(out_dir, exist_ok=True)
                    self._last_out_dir = out_dir
                    out_base = _unique_base(
                        out_dir,
                        _fit_name(_safe_filename(self._video_title), out_dir),
                        ext)
            else:
                out_dir = folder
                out_base = _unique_base(
                    folder,
                    _fit_name(_safe_filename(self._video_title), folder),
                    ext)
            self.cancel_flag = False
            self._dl_is_mp3 = mp3
            self._can_continue = False
            self.set_busy(True)
            self.progress_reset()
            self.btn_open.config(state="disabled")
            self.set_status(f"Загрузка ({what})…")
            threading.Thread(target=self._worker_download,
                             args=(url, opt, out_dir, self._selected_browser(),
                                   mp3, bitrate, embed_cover, out_base, frag,
                                   active_proxy, stt_on, stt_model, stt_lang, tr_on, tr_lang),
                             daemon=True).start()

        def _hook(self, d):
            if self.cancel_flag:
                raise yt_dlp.utils.DownloadCancelled("Отменено пользователем")
            st = d.get("status")
            if st == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                self.ui(lambda: self.set_progress(d.get("downloaded_bytes") or 0, total,
                                                  d.get("speed"), d.get("eta")))
            elif st == "finished":
                self.ui(lambda: self._merge_phase())

        def _merge_phase(self):
            self.progress.config(mode="indeterminate")
            self.progress.start(40)
            # строку прогресса не очищаем: пользователь видит итог «100/100 %»
            if self._dl_is_mp3:
                self.set_status("Конвертация звука в MP3 (ffmpeg)…")
            else:
                self.set_status("Склейка видео и звука через ffmpeg (без потери качества)…")

        def _worker_download(self, url, opt, out_dir, cookies, mp3=False, bitrate="",
                             embed_cover=False, out_base="", frag=None, proxy=None,
                             stt=False, stt_model="base", stt_lang="auto",
                             tr_on=False, tr_lang="ru"):
            pass  # заглушка для структуры; ниже — реальная версия
            def pp_hook(d):
                # «Отмена» прерывает и постобработку (склейку): если ffmpeg
                # завис, пользователь не остаётся один на один с зависанием
                if self.cancel_flag:
                    raise yt_dlp.utils.DownloadCancelled("Отменено пользователем")
                if d.get("status") == "started" and d.get("postprocessor") == "Merger":
                    self.ui(self._merge_phase)

            def warn_cb(text):
                self.ui(lambda: self.set_status(text))

            # фрагмент: полный ролик качаем во временную папку, вырезаем
            # и удаляем её; фрагмент же сохраняется в настоящую папку
            # сохранения (save_dir) — вместе с расшифровкой и переводом
            temp_dir = None
            save_dir = out_dir
            if frag:
                temp_dir = tempfile.mkdtemp(prefix="givideo_frag_")
                out_dir = temp_dir
                out_base = "video"

            base_opts = {
                "quiet": True,
                "no_warnings": True,
                "noprogress": True,
                "noplaylist": True,
                "playlist_items": "1",
                "format": opt["fmt"],
                "outtmpl": {"default": os.path.join(out_dir, (out_base or "%(title)s") + ".%(ext)s")},
                "ffmpeg_location": find_ffmpeg(),
                # 10 повторов с паузой 5 с: кратковременный сон компьютера
                # или переподключение Wi-Fi переживаются автоматически
                # (докачка с места остановки по HTTP Range)
                "retries": 10,
                "fragment_retries": 10,
                "retry_sleep_functions": {"http": 5.0, "fragment": 5.0},
                "socket_timeout": 30,
                "concurrent_fragment_downloads": 4,
                # проверять выбранные форматы перед скачиванием: если поток
                # оказался с DRM (бывает у Vimeo), автоматически берётся следующий
                "check_formats": "selected",
                "progress_hooks": [self._hook],
                "postprocessor_hooks": [pp_hook],
            }
            if proxy:
                base_opts["proxy"] = proxy
            if mp3:
                # только звук + перекодирование в MP3 через ffmpeg (libmp3lame);
                # «high» в format_id помогает сайтам без метаданных (OK.ru)
                base_opts["format"] = "bestaudio[format_id*=high]/bestaudio/best"
                pps = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                        "preferredquality": bitrate}]
                if embed_cover:
                    base_opts["writethumbnail"] = True
                    pps.append({"key": "EmbedThumbnail", "already_have_thumbnail": False})
                base_opts["postprocessors"] = pps
            try:
                info, _clients = run_ydl(url, base_opts, download=True,
                                         clients_hint=self.current_clients,
                                         cookies_browser=cookies,
                                         warn=warn_cb)
                req = (info.get("requested_downloads") or [{}])[0]
                path = req.get("filepath") or req.get("filename") or ""
                if frag and path and os.path.isfile(path):
                    start, end, exact = frag
                    self.ui(lambda: self.set_status("Вырезаю фрагмент (ffmpeg)…"))
                    ext = os.path.splitext(path)[1] or ".mp4"
                    base = _fit_name(_safe_filename(self._video_title),
                                     out_dir, reserve=45)
                    if start and end:
                        tag = f"фрагмент {_fmt_tc_file(start)}-{_fmt_tc_file(end)}"
                    elif start:
                        tag = f"фрагмент с {_fmt_tc_file(start)}"
                    else:
                        tag = f"фрагмент по {_fmt_tc_file(end or 0)}"
                    dst = os.path.join(save_dir, _unique_base(save_dir, f"{base} ({tag})",
                                                             ext) + ext)
                    if _cut_fragment(find_ffmpeg(), path, dst, start or 0.0, end, exact):
                        path = dst
                    else:
                        # фолбэк: сохраняем полный ролик, чтобы работа не пропала
                        full = os.path.join(save_dir, _unique_base(save_dir, base,
                                                                  ext) + ext)
                        try:
                            shutil.move(path, full)
                            path = full
                        except Exception:
                            pass
                        self.ui(lambda: self._download_failed(
                            "Не удалось вырезать фрагмент (ffmpeg). "
                            "Сохранён полный ролик:\n" + path))
                        return
                txt = html = rtf = tr = None
                if stt and path and os.path.isfile(path):
                    txt, html, rtf, tr = self._stt_for_media(
                        path, stt_model, url, stt_lang, tr_on, tr_lang)
                self.ui(lambda: self._download_done(path, txt, html, rtf, tr,
                                                    stt))
            except yt_dlp.utils.DownloadCancelled:
                self.ui(self._download_cancelled)
            except yt_dlp.utils.YoutubeDLError as e:
                msg = str(e)
                self.ui(lambda: self._download_failed(msg))
            except Exception:
                self.ui(lambda: self._download_failed(traceback.format_exc(limit=3)))
            finally:
                if temp_dir:
                    shutil.rmtree(temp_dir, ignore_errors=True)

        def _worker_playlist(self, playlist, opt, pl_dir, cookies, mp3=False, bitrate="",
                             codec=None, proxy=None, stt=False, stt_model="base",
                             stt_lang="auto", tr_on=False, tr_lang="ru"):
            """Скачивает все видео плейлиста: по одному через run_ydl,
            с докачкой, пропуском готовых и отчётом по ошибкам.
            Папка pl_dir подготовлена в start_download."""
            def warn_cb(text):
                self.ui(lambda: self.set_status(text))

            entries = playlist["entries"]
            total = len(entries)

            base_opts = {
                "quiet": True,
                "no_warnings": True,
                "noprogress": True,
                "format": opt["fmt"],
                "ffmpeg_location": find_ffmpeg(),
                # как в одиночной загрузке: сон/обрыв переживаются автоматически
                "retries": 10,
                "fragment_retries": 10,
                "retry_sleep_functions": {"http": 5.0, "fragment": 5.0},
                "socket_timeout": 30,
                "concurrent_fragment_downloads": 4,
                "progress_hooks": [self._hook],
            }
            if proxy:
                base_opts["proxy"] = proxy
            if mp3:
                base_opts["format"] = "bestaudio[format_id*=high]/bestaudio/best"
                base_opts["postprocessors"] = [
                    {"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                     "preferredquality": bitrate}]

            ok = err = skip = 0
            txt_n = 0
            errors = []

            def done(ok_n, err_n, skip_n, cancelled=False):
                self._can_continue = err_n > 0 or cancelled
                self.set_busy(False)
                self.btn_open.config(state="normal")
                parts = [f"Скачано {ok_n} из {total}"]
                if skip_n:
                    parts.append(f"уже были: {skip_n}")
                if err_n:
                    parts.append(f"с ошибками: {err_n}")
                if stt and txt_n:
                    parts.append(f"расшифровок: {txt_n}")
                head = "Отменено: " if cancelled else "Готово: "
                tail = ("\n" + "\n".join(errors[:3])) if errors else ""
                self.set_status(head + ", ".join(parts) + "." + tail)

            for idx, ent in enumerate(entries, 1):
                if self.cancel_flag:
                    self.ui(lambda o=ok, e=err, s=skip: done(o, e, s, cancelled=True))
                    return
                url_e = ent.get("url") or ""
                title_e = ent.get("title") or f"видео {idx}"
                if not url_e:
                    err += 1
                    errors.append(f"{idx}. {title_e}: нет ссылки")
                    continue
                prefix = f"{idx:02d} - "
                base = _safe_filename(prefix + title_e,
                                      max_len=_dir_name_cap(pl_dir))
                item_dir = os.path.join(pl_dir, base)
                if stt:
                    # расшифровка: каждый ролик в своей подпапке; докачка —
                    # в ту же подпапку (файл с таким номером уже готов — пропуск)
                    exists = os.path.isdir(item_dir) and any(
                        not f.lower().endswith(".part")
                        for f in os.listdir(item_dir))
                else:
                    # докачка: готовый файл с таким номером уже есть — пропуск
                    # (.part не считается — он недокачан и будет продолжен)
                    exists = any(f.lower().startswith(prefix.lower())
                                 and not f.lower().endswith(".part")
                                 for f in os.listdir(pl_dir))
                if exists:
                    skip += 1
                    self.ui(lambda i=idx, t=title_e, c=skip, n=total:
                            self.set_status(f"[{i}/{n}] уже скачано: {t}"))
                    continue
                self.ui(lambda i=idx, t=title_e, n=total:
                        self.set_status(f"Скачиваю {i}/{n}: {t}"))
                self.ui(self.progress_reset)
                opts = dict(base_opts)
                opts["format"] = self._playlist_format_selector(opt.get("height"), codec)
                if stt:
                    os.makedirs(item_dir, exist_ok=True)
                    fbase = _fit_name(_safe_filename(prefix + title_e),
                                      item_dir)
                    opts["outtmpl"] = {"default": os.path.join(item_dir,
                                                               fbase + ".%(ext)s")}
                else:
                    fbase = _fit_name(_safe_filename(prefix + title_e), pl_dir)
                    opts["outtmpl"] = {"default": os.path.join(pl_dir,
                                                               fbase + ".%(ext)s")}
                try:
                    v, _cl = run_ydl(url_e, opts, download=True,
                                     clients_hint=self.current_clients,
                                     cookies_browser=cookies, warn=warn_cb)
                    # настоящее название — из yt-dlp: плоский список плейлиста
                    # может не содержать названий (тогда файл назван по id)
                    real_title = v.get("title") or title_e
                    cur_path = (v.get("requested_downloads") or [{}])[0].get(
                        "filepath") or ""
                    if cur_path and os.path.isfile(cur_path):
                        cur_path = _rename_with_index(item_dir if stt else pl_dir,
                                                      cur_path, prefix, real_title)
                    if stt:
                        # подпапка была названа по названию из списка —
                        # переименовать по настоящему названию ролика
                        item_dir = _rename_dir(item_dir, prefix + real_title)
                        if cur_path and os.path.isfile(cur_path):
                            self._stt_for_media(cur_path, stt_model, url_e,
                                                stt_lang, tr_on, tr_lang)
                            txt_n += 1
                    ok += 1
                except yt_dlp.utils.DownloadCancelled:
                    self.ui(lambda o=ok, e=err, s=skip: done(o, e, s, cancelled=True))
                    return
                except yt_dlp.utils.YoutubeDLError as e:
                    err += 1
                    errors.append(f"{idx}. {title_e}: {str(e)[:120]}")
                except Exception as e:
                    err += 1
                    errors.append(f"{idx}. {title_e}: {type(e).__name__}")
            self.ui(lambda o=ok, e=err, s=skip: done(o, e, s))

        def _download_done(self, path, txt=None, html=None, rtf=None, tr=None,
                           stt=False):
            self._can_continue = False
            self.set_busy(False)
            # оставляем финальную строку прогресса «100/100 % · размер / размер»
            if self._last_progress:
                self.set_progress(*self._last_progress)
            else:
                self.progress_label.config(text="")
            self.btn_open.config(state="normal")
            if path:
                # компактно: папка + короткие имена (полные пути длинные
                # и растягивали окно; все файлы лежат в одной папке)
                msg = f"Готово! Файлы в папке:\n{os.path.dirname(path)}"
                msg += f"\nфайл: {os.path.basename(path)}"
                if txt:
                    msg += (f"\nрасшифровка (TXT, RTF, HTML): "
                            f"{os.path.basename(txt)} и рядом .rtf/.html")
                elif stt:
                    # не затираем причину сбоя расшифровки — пользователь
                    # должен знать, почему файла нет
                    err = getattr(self, "_stt_error", "")
                    msg += ("\nРасшифровка не удалась: " + err) if err else \
                           "\nРасшифровка не удалась."
                if tr:
                    tr_txt, _tr_rtf, _tr_html = tr
                    msg += (f"\nперевод (TXT, RTF, HTML) — в подпапке «перевод»: "
                            f"{os.path.basename(tr_txt)} и рядом .rtf/.html")
                elif txt and getattr(self, "_tr_failed_note", ""):
                    # перевод был включён, но не выполнен — объясняем почему
                    msg += "\n" + self._tr_failed_note
                self.set_status(msg)
            else:
                self.set_status("Готово!")

        def _download_cancelled(self):
            # .part сохранён — «Продолжить» докачает с места остановки
            self._can_continue = True
            self.set_busy(False)
            self.set_status("Загрузка отменена. Нажмите «Продолжить», чтобы докачать.")

        def _download_failed(self, msg):
            # частичная загрузка в .part сохранена — можно докачать
            self._can_continue = True
            self.set_busy(False)
            self.set_status(f"Ошибка:{error_hint(msg)}\n{msg[:300]}\n"
                            f"Частично скачанное сохранено — нажмите «Продолжить».")
            messagebox.showerror(APP_TITLE, msg[:1200] + error_hint(msg), parent=self.root)

    root = tk.Tk()
    instance = App(root)
    if test_hook:
        test_hook(root, instance)
        root.destroy()
        return
    root.mainloop()


# --------------------------------------------------------------- selftest
# Запуск: программа.exe --selftest [URL] --log PATH [--outdir DIR]
# Работает без GUI: проверяет yt-dlp/ffmpeg и (если задан URL) скачивает
# фрагмент видео. Результат пишет в файл лога, код возврата 0/1.


def run_selftest(url=None, log_path=None, out_dir=None, mp3=False):
    import tempfile

    lines = []
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        lines.append(f"[{'OK' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
        if not cond:
            ok = False

    try:
        ytdlp_ver = yt_dlp.version.__version__ if yt_dlp else ""
    except Exception:
        ytdlp_ver = "?"
    check("yt-dlp импортирован", yt_dlp is not None, ytdlp_ver)
    try:
        import curl_cffi
        check("curl_cffi (имперсонация браузера)", True, curl_cffi.__version__)
    except Exception as e:
        check("curl_cffi (имперсонация браузера)", False, str(e)[:80])
    try:
        import faster_whisper
        check("faster_whisper (распознавание речи)", True,
              faster_whisper.__version__)
    except Exception as e:
        check("faster_whisper (распознавание речи)", False, str(e)[:80])
    ff = find_ffmpeg()
    ff_found = ff != "ffmpeg" or bool(subprocess.run(["where", "ffmpeg"], capture_output=True).returncode == 0)
    check("ffmpeg найден", ff_found, ff)
    if ff_found:
        try:
            r = subprocess.run([ff, "-version"], capture_output=True, timeout=20)
            first = (r.stdout or b"").decode("utf-8", "ignore").splitlines()
            check("ffmpeg запускается", r.returncode == 0, first[0] if first else "")
        except Exception as e:
            check("ffmpeg запускается", False, str(e))

    if url:
        out_dir = out_dir or tempfile.mkdtemp(prefix="ytdl_selftest_")

        def opts_builder():
            opts = {
                "quiet": True, "no_warnings": True, "noprogress": True,
                # bv+ba/b — фолбэк для сайтов без совмещённых форматов (Coub и др.)
                "format": "bv*[height<=240]+ba/b[height<=240]/bv*+ba/b",
                "outtmpl": {"default": os.path.join(out_dir, "selftest_%(id)s.%(ext)s")},
                "ffmpeg_location": ff,
                "retries": 2, "socket_timeout": 30,
            }
            if mp3:
                opts["format"] = "bestaudio/best"
                opts["writethumbnail"] = True
                opts["postprocessors"] = [
                    {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"},
                    {"key": "EmbedThumbnail", "already_have_thumbnail": False},
                ]
            return opts

        final_path = None
        try:
            info, _cl = run_ydl(url, opts_builder(), download=True, warn=lines.append)
            req = (info.get("requested_downloads") or [{}])[0]
            final_path = req.get("filepath") or req.get("filename")
            size = os.path.getsize(final_path) if final_path and os.path.isfile(final_path) else 0
            check("тестовая загрузка видео", size > 0, f"{final_path} ({_fmt_size(size)})")
        except Exception as e:
            check("тестовая загрузка видео", False, str(e)[:300])
        finally:
            # прибираем тестовые файлы
            if out_dir and os.path.isdir(out_dir):
                for name in os.listdir(out_dir):
                    try:
                        os.remove(os.path.join(out_dir, name))
                    except OSError:
                        pass

    text = ("SELFTEST " + ("PASSED" if ok else "FAILED") + "\n") + "\n".join(lines) + "\n"
    if log_path:
        try:
            with open(log_path, "w", encoding="utf-8") as fh:
                fh.write(text)
        except OSError:
            pass
    try:
        if sys.stdout:
            sys.stdout.write(text)
    except Exception:
        pass
    return 0 if ok else 1


def main():
    args = sys.argv[1:]
    if "--selftest" in args:
        url = None
        log_path = None
        out_dir = None
        mp3 = False
        i = args.index("--selftest")
        rest = args[i + 1:]
        j = 0
        while j < len(rest):
            a = rest[j]
            if a == "--log" and j + 1 < len(rest):
                log_path = rest[j + 1]
                j += 2
            elif a == "--outdir" and j + 1 < len(rest):
                out_dir = rest[j + 1]
                j += 2
            elif a == "--mp3":
                mp3 = True
                j += 1
            elif not a.startswith("-") and url is None:
                url = a
                j += 1
            else:
                j += 1
        sys.exit(run_selftest(url, log_path, out_dir, mp3=mp3))
    run_gui()


if __name__ == "__main__":
    if "--stt-worker" in sys.argv:
        # внутренний режим: изолированный процесс распознавания GigaAM
        # (torch живёт только здесь; аргумент — путь к task.json)
        _run_stt_worker(sys.argv[sys.argv.index("--stt-worker") + 1])
        sys.exit(0)
    main()
