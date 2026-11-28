# -*- coding: utf-8 -*-
"""GiVideo Mobile (beta): скачивание видео на Android движком yt-dlp.

Бета-ограничения по сравнению с Windows-версией:
- без ffmpeg на устройстве — скачиваются одиночные потоки
  («всё в одном файле»), отдельно-видео-плюс-звук не склеиваются;
- нет расшифровки/перевода (faster-whisper на Android не работает);
- MP3-конвертация недоступна.
"""
import os
import re
import socket

import yt_dlp


# --- DNS: обход блокировок + принудительный IPv4 --------------------------
# 1) Если системный DNS не может разрешить имя («Failed to resolve …
#    Errno 7» — типично для заблокированных сайтов), адрес берётся через
#    DNS-over-HTTPS по IP: серверы 1.1.1.1 и 8.8.8.8 доступны без DNS.
# 2) Приоритет IPv4: через VPN-туннель IPv6 часто оказывается «чёрной
#    дырой» — каждый такой адрес стоил 30 с таймаута, и шаг «определяю
#    ролик» зависал на минутах. Поэтому для имён всегда запрашиваются
#    только A-записи (IPv4) — TLS SNI и Host при этом корректны (берутся
#    из URL, а не из getaddrinfo).
_DOH_SERVERS = ("https://1.1.1.1/dns-query?name=%s&type=A",
                "https://8.8.8.8/resolve?name=%s&type=A")
_doh_cache = {}          # имя → [IPv4, …]
_doh_installed = False


def _is_ip(host):
    return bool(re.match(r"^\d{1,3}(\.\d{1,3}){3}$", host))


def _doh_resolve_all(host):
    """Все IPv4-адреса host через DoH-серверы (JSON API) или None."""
    if host in _doh_cache:
        return _doh_cache[host]
    import json
    import urllib.request
    for tmpl in _DOH_SERVERS:
        try:
            req = urllib.request.Request(
                tmpl % host, headers={"accept": "application/dns-json"})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = json.loads(r.read().decode("utf-8"))
            answers = [a["data"] for a in data.get("Answer", [])
                       if a.get("type") == 1]
            if answers:
                _doh_cache[host] = answers
                return answers
        except Exception:
            continue
    return None


def _doh_resolve(host):
    ips = _doh_resolve_all(host)
    return ips[0] if ips else None


def _patched_getaddrinfo(host, *args, **kwargs):
    if (isinstance(host, str) and "." in host and not _is_ip(host)
            and not host.endswith(".local")):
        ips = _doh_resolve_all(host)
        if ips:
            # только IPv4: IPv6 через VPN-туннель может быть чёрной дырой
            results = []
            for ip in ips:
                try:
                    results += _orig_getaddrinfo(ip, *args, **kwargs)
                except socket.gaierror:
                    continue
            if results:
                return results
        # DoH недоступен — системное разрешение; при сбое — DoH-кэш
        try:
            return _orig_getaddrinfo(host, *args, **kwargs)
        except socket.gaierror:
            ips = _doh_cache.get(host) or []
            for ip in ips:
                try:
                    return _orig_getaddrinfo(ip, *args, **kwargs)
                except socket.gaierror:
                    continue
            raise
    return _orig_getaddrinfo(host, *args, **kwargs)


def _install_doh():
    global _orig_getaddrinfo, _doh_installed
    if _doh_installed:
        return
    _orig_getaddrinfo = socket.getaddrinfo
    socket.getaddrinfo = _patched_getaddrinfo
    _doh_installed = True


_orig_getaddrinfo = socket.getaddrinfo
_install_doh()


def _normalize_url(url):
    """Приводит ссылки к виду, который понимают экстракторы yt-dlp
    (копия логики desktop-версии)."""
    if "m.dzen.ru" in url:
        url = url.replace("m.dzen.ru", "dzen.ru", 1)
    return url


def _safe_filename(name, max_len=120):
    """Запрещённые символы → '_', хвостовые точки/пробелы, лимит длины."""
    name = re.sub(r'[<>:"/\\|?*]', "_", name).strip(" .")
    if len(name) > max_len:
        name = name[:max_len].rstrip(" .")
    return name or "video"


def _unique_dir(path):
    """Свободная подпапка: при конфликте «-2», «-3»…"""
    if not os.path.exists(path):
        return path
    n = 2
    while n <= 999:
        cand = "%s-%d" % (path, n)
        if not os.path.exists(cand):
            return cand
        n += 1
    return path


def _human_error(e):
    """Переводит частые сетевые ошибки на понятный язык."""
    s = str(e)
    low = s.lower()
    if ("failed to resolve" in low or "errno 7" in low
            or "no address associated" in low or "name or service not known" in low):
        return RuntimeError(
            "Сайт не открывается: имя сайта не удалось найти через DNS "
            "— похоже, доступ к нему ограничен в вашей сети. "
            "VK и большинство сайтов обычно доступны; для YouTube, как "
            "правило, нужен VPN на телефоне. Попробуйте ссылку VK.")
    if ("timed out" in low or "timeout" in low or "10060" in low):
        return RuntimeError("Сайт не отвечает (таймаут) — проверьте "
                            "интернет и попробуйте ещё раз.")
    if ("handshake operation" in low and "timed out" in low) or \
            ("ssl" in low and "handshake" in low):
        return RuntimeError(
            "TCP-соединение с YouTube проходит, но TLS-рукопожатие "
            "обрывается — трафик приложения идёт мимо VPN/обхода (обычно "
            "обход туннелирует только выбранные приложения). Решения: "
            "1) добавьте GiVideo Mobile (com.givideo.mobile) в список "
            "приложений вашего VPN/обхода или включите туннель для всех "
            "приложений; 2) укажите в поле «Прокси» адрес локального "
            "прокси вашего обхода (например 127.0.0.1:8888) и скачайте "
            "снова.")
    if "sign in to confirm" in low or "not a bot" in low:
        return RuntimeError("YouTube пометил IP вашего VPN как "
                            "подозрительный («вы не робот»). Смените "
                            "сервер VPN (другую страну) и попробуйте "
                            "снова, либо скачайте ролик в Windows-версии.")
    return RuntimeError(str(e)[:300])


def _short_reason(e):
    """Короткая причина сбоя для строки статуса."""
    s = str(e)
    low = s.lower()
    if "failed to resolve" in low or "errno 7" in low:
        return "DNS не находит сайт"
    if "timed out" in low or "timeout" in low:
        return "таймаут сети"
    if "sign in to confirm" in low or "not a bot" in low:
        return "YouTube: «вы не робот» (IP от VPN)"
    if "http error 403" in low:
        return "HTTP 403 (доступ запрещён)"
    if "video unavailable" in low:
        return "ролик недоступен"
    return s[:90]


def _net_selftest(cb):
    """Одноразовая сетевая самопроверка для www.youtube.com: покажет,
    на каком слое затык — DNS, TCP-соединение или HTTPS."""
    try:
        ips = _doh_resolve_all("www.youtube.com")
        ip = ips[0] if ips else None
        if not ip:
            try:
                ip = _orig_getaddrinfo("www.youtube.com", 443,
                                       socket.AF_INET,
                                       socket.SOCK_STREAM)[0][4][0]
            except Exception:
                cb.progress(-1, "Сеть: DNS не находит www.youtube.com "
                                "(нужен VPN или другая сеть)")
                return "dns"
        cb.progress(-1, "Сеть: DNS ✓ (www.youtube.com = %s)" % ip)
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(6)
        try:
            s.connect((ip, 443))
            cb.progress(-1, "Сеть: соединение с YouTube ✓")
        except Exception as e:
            cb.progress(-1, "Сеть: соединение с %s:443 НЕ проходит (%s) — "
                            "VPN не пропускает YouTube для этого "
                            "приложения" % (ip, str(e)[:50]))
            return "tcp"
        finally:
            s.close()
        import urllib.error
        import urllib.request
        try:
            req = urllib.request.Request("https://www.youtube.com/",
                                         headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=12) as r:
                cb.progress(-1, "Сеть: HTTPS ✓ (код %s)" % r.status)
        except urllib.error.HTTPError as e:
            cb.progress(-1, "Сеть: HTTPS ✓ (код %s — это нормально)"
                        % e.code)
        except Exception as e:
            cb.progress(-1, "Сеть: HTTPS не отвечает (%s)" % str(e)[:60])
            return "tls"
        return "ok"
    except Exception:
        return "?"


def _extract_title(url, clients, proxy=""):
    """Название ролика (для подпапки) — выделил для лимита времени."""
    import yt_dlp
    o = {"quiet": True, "no_warnings": True, "noplaylist": True,
         "playlist_items": "1", "socket_timeout": 30}
    if clients:
        o["extractor_args"] = {"youtube": {"player_client": clients}}
    if proxy:
        o["proxy"] = proxy
    with yt_dlp.YoutubeDL(o) as ydl:
        info = ydl.extract_info(url, download=False)
        if info.get("entries"):
            info = info["entries"][0] or {}
        return info.get("title") or "video"


def _with_timeout(fn, seconds, timeout_msg):
    """Выполняет fn с лимитом времени: yt-dlp перебирает клиентов
    YouTube без внутреннего ограничения, и через медленный VPN шаг
    «определяю ролик» мог висеть минутами. Поток не убивается — он
    завершится сам и результат просто не будет использован."""
    import threading
    box = {}

    def run():
        try:
            box["ok"] = fn()
        except Exception as e:
            box["err"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        raise RuntimeError(timeout_msg)
    if "err" in box:
        raise box["err"]
    return box["ok"]


def download(url, quality, out_dir, cb, proxy=""):
    """Скачивает url в out_dir (подпапка по названию ролика).

    quality: "best" / "720" / "480" / "360" — одиночный поток
    (видео+звук в одном файле, как их отдаёт сайт).
    proxy: адрес локального прокси обхода (напр. «127.0.0.1:8888»,
    «http://127.0.0.1:8888», «socks5://127.0.0.1:1080») или пусто.
    cb — Java-объект с методами progress(String) и логом статуса.
    Возвращает путь к скачанному файлу (str)."""
    url = _normalize_url((url or "").strip())
    if not url:
        raise ValueError("Пустая ссылка.")

    # прокси обхода: голый «host:port» → http://host:port
    proxy = (proxy or "").strip()
    if proxy and "://" not in proxy:
        proxy = "http://" + proxy
    if proxy:
        cb.progress(-1, "Через прокси %s" % proxy)

    # одиночный поток: «всё в одном» — без склейки (ffmpeg на устройстве
    # недоступен). best — лучший такой; с ограничением высоты — первый
    # подходящий по высоте, иначе fallback на best
    if quality == "best":
        fmt = "best"
    else:
        h = int(quality)
        fmt = ("best[height<=%d]/best[height<=%d]/best"
               % (h, h + 60))

    last_cb = [0]

    def hook(d):
        try:
            if cb.isCancelled():
                raise yt_dlp.utils.DownloadCancelled("Отменено пользователем")
            if d.get("status") == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                got = d.get("downloaded_bytes") or 0
                pct = int(got * 100 / total) if total else -1
                speed = d.get("speed") or 0
                msg = "%d%% · %.1f МБ" % (max(pct, 0), got / 1048576.0)
                if speed:
                    msg += " · %.1f МБ/с" % (speed / 1048576.0)
                # колбэк не чаще ~2 раз в секунду (UI не захламлять)
                import time
                if time.time() - last_cb[0] > 0.5:
                    last_cb[0] = time.time()
                    cb.progress(pct if pct >= 0 else -1, msg)
            elif d.get("status") == "finished":
                cb.progress(100, "Загрузка завершена, сохраняю…")
        except Exception:
            pass  # колбэк не должен ронять скачивание

    def warn(msg):
        try:
            cb.progress(-1, str(msg)[:160])
        except Exception:
            pass

    # наборы клиентов YouTube: через VPN одни клиенты проходят, другие
    # виснут или ловят «вы не робот» — ротация между попытками.
    # ВАЖНО: клиент tv_embedded в yt-dlp 2026.10.26 БОЛЬШЕ НЕ СУЩЕСТВУЕТ
    # (валидные: android_vr, ios, mweb, tv, tv_downgraded, tv_samsung,
    # tv_simply, visionos, web, web_creator, web_embedded, web_music,
    # web_safari), а дефолт этой версии — tv_samsung, visionos, web.
    client_sets = [
        None,                                    # дефолт yt-dlp: tv_samsung, visionos, web
        ["ios", "android_vr"],                   # приложения-клиенты, без «вы не робот»
        ["mweb", "tv", "web_safari"],            # веб-фолбэки
    ]

    def _base_opts(clients):
        o = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "noplaylist": True,
            "playlist_items": "1",
            "format": fmt,
            "retries": 10,
            "fragment_retries": 10,
            "socket_timeout": 30,
            "concurrent_fragment_downloads": 2,
            "progress_hooks": [hook],
        }
        if proxy:
            o["proxy"] = proxy
        if clients:
            o["extractor_args"] = {"youtube": {"player_client": clients}}
        return o

    # --- сетевая самопроверка (один раз): покажет, на каком слое затык,
    # если загрузка снова не пройдёт — DNS / соединение / HTTPS
    _net_selftest(cb)

    # 1) метаданные (название) — до 3 попыток со сменой клиентов:
    # через VPN первая попытка часто не укладывается в лимит
    title = None
    last_meta_err = None
    for attempt in range(3):
        clients = client_sets[attempt % len(client_sets)]
        lbl = "дефолт yt-dlp" if clients is None else "/".join(clients)
        cb.progress(-1, "Определяю ролик… (попытка %d из 3, клиенты: %s)"
                    % (attempt + 1, lbl))
        try:
            title = _with_timeout(
                lambda c=clients, p=proxy: _extract_title(url, c, p), 120,
                "Ролик не определяется за 2 минуты — сеть слишком медленная "
                "(VPN?) или YouTube недоступен. Проверьте VPN и попробуйте "
                "ещё раз, либо используйте ссылку VK.")
            last_meta_err = None
            break
        except Exception as e:
            last_meta_err = e
            if attempt < 2 and not cb.isCancelled():
                cb.progress(-1, "Попытка %d не удалась (%s) — пробую ещё раз…"
                            % (attempt + 1, _short_reason(e)))
                import time
                time.sleep(3)
    if title is None:
        raise _human_error(last_meta_err)

    sub = _unique_dir(os.path.join(out_dir, _safe_filename(title)))
    os.makedirs(sub, exist_ok=True)

    # 2) загрузка — до 3 попыток со сменой клиентов; недокачанное
    # (.part) yt-dlp продолжает с места обрыва автоматически
    import time
    for attempt in range(3):
        clients = client_sets[attempt % len(client_sets)]
        o = _base_opts(clients)
        o["outtmpl"] = {"default": os.path.join(sub, "%(title)s.%(ext)s")}
        lbl = "дефолт" if clients is None else "/".join(clients)
        cb.progress(-1, "Скачиваю… (попытка %d из 3, клиенты: %s)"
                    % (attempt + 1, lbl) if attempt else "Скачиваю…")
        try:
            with yt_dlp.YoutubeDL(o) as ydl:
                ydl.download([url])
            break
        except yt_dlp.utils.DownloadCancelled:
            raise
        except Exception as e:
            if attempt == 2:
                raise _human_error(e)
            cb.progress(-1, "Сбой загрузки (%s) — продолжаю с места "
                            "обрыва…" % _short_reason(e))
            time.sleep(3)

    # найти скачанный файл (самый свежий в подпапке)
    best = None
    for f in os.listdir(sub):
        p = os.path.join(sub, f)
        if best is None or os.path.getmtime(p) > os.path.getmtime(best):
            best = p
    if not best:
        raise RuntimeError("Файл не найден после загрузки.")
    return best
