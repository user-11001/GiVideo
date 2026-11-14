# -*- coding: utf-8 -*-
"""Тесты расшифровки речи: время, buckets, TXT без таймкодов, HTML, RTF,
язык речи, модель поставки."""

import io
import os
import re
import shutil
import sys

sys.stdout.reconfigure(errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app  # noqa: E402

failures = []


def check(name, got, want):
    if got == want:
        print("OK  %s" % name)
    else:
        failures.append(name)
        print("FAIL %s: got %r, want %r" % (name, got, want))


# _fmt_stt_time
check("fmt 0", app._fmt_stt_time(0), "0:00")
check("fmt 10", app._fmt_stt_time(10), "0:10")
check("fmt 65", app._fmt_stt_time(65), "1:05")
check("fmt 3723", app._fmt_stt_time(3723), "1:02:03")

# _stt_buckets: пример пользователя — слово началось после 0:10 → следующий bucket
words = [
    (0.0, 1.0, " Добрый"), (1.0, 2.0, " вечер,"), (2.0, 3.0, " очень"),
    (3.0, 4.0, " рад"), (4.0, 5.0, " вас"), (5.0, 6.0, " всех"),
    (6.0, 7.0, " видеть"), (7.0, 8.0, " и"), (10.1, 11.0, " слышать!"),
]
check("buckets пример", app._stt_buckets(words),
      [(0, "Добрый вечер, очень рад вас всех видеть и"),
       (10, "слышать!")])

# пустые окна пропускаются; порядок по времени
words2 = [(35.0, 36.0, " привет"), (12.0, 13.0, " пока")]
check("buckets пустые окна", app._stt_buckets(words2),
      [(10, "пока"), (30, "привет")])

# _html_escape
check("html escape &<>", app._html_escape("a & <b> \"c\""),
      "a &amp; &lt;b&gt; &quot;c&quot;")
check("html escape юникод", app._html_escape("Привет"), "Привет")

# _write_transcript_txt: ссылка на видео первой строкой, далее чистый
# текст без таймкодов (разбивка по ~80 символам), кодировка (BOM),
# переводы строк Windows
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp_test.txt")
url = "https://vkvideo.ru/video-127193987_456239586"
long_text = ("Добрый вечер, очень рад вас всех видеть и слышать! Сегодня мы "
             "поговорим о том, как расшифровать речь из видео. Каждые десять "
             "секунд мы будем отмечать таймкод и слова, которые прозвучали.")
app._write_transcript_txt(p, url, long_text)
raw = io.open(p, "rb").read()
check("txt BOM (utf-8-sig)", raw.startswith(b"\xef\xbb\xbf"), True)
check("txt переводы строк Windows", b"\r\n" in raw, True)
text = raw.decode("utf-8-sig")
check("txt ссылка первой строкой", text.splitlines()[0] == "Видео: " + url, True)
check("txt пустая строка после ссылки", text.splitlines()[1] == "", True)
check("txt фраза", "Добрый вечер, очень рад вас всех видеть и слышать!" in text, True)
check("txt без таймкодов", "0:00" not in text and "0:10" not in text, True)
check("txt переносы только Windows",
      "\r" in text and text.replace("\r\n", "").count("\n") == 0, True)
lines = text.replace("\r\n", "\n").split("\n")
check("txt несколько строк", len(lines) >= 3, True)
check("txt строки не длиннее 80 символов",
      all(len(l) <= 80 for l in lines if l), True)
os.remove(p)

# язык речи: ключи выпадающего списка → коды faster-whisper
check("lang auto → None (определяется сама)",
      app._STT_LANG_CODES.get("auto"), None)
check("lang ru → ru", app._STT_LANG_CODES.get("ru"), "ru")
check("lang en → en", app._STT_LANG_CODES.get("en"), "en")
check("lang zh → zh", app._STT_LANG_CODES.get("zh"), "zh")
check("lang ja → ja", app._STT_LANG_CODES.get("ja"), "ja")
check("lang неизвестный ключ → безопасный None",
      app._STT_LANG_CODES.get("de"), None)
check("lang имена для статуса", app._STT_LANG_NAMES.get("en"), "английский")
check("lang имена для статуса (zh/ja)",
      (app._STT_LANG_NAMES.get("zh"), app._STT_LANG_NAMES.get("ja")),
      ("китайский", "японский"))
check("lang без пробелов: ja/zh/yue",
      app._STT_NO_SPACE_LANGS == {"ja", "zh", "yue"}, True)

# _stt_buckets: разделитель слов (по умолчанию пробел)
check("buckets разделитель по умолчанию — пробел",
      app._stt_buckets([(0.0, 1.0, " привет"), (2.0, 3.0, " мир")]),
      [(0, "привет мир")])
check("buckets sep='' — вплотную (японский)",
      app._stt_buckets([(0.0, 1.0, " こ"), (1.0, 2.0, " ん"), (2.0, 3.0, " に"),
                        (11.0, 12.0, " ち"), (12.0, 13.0, " は")], sep=""),
      [(0, "こんに"), (10, "ちは")])

# _rtf_escape: спецсимволы, переводы строк, кириллица — в \u-эскейпы
check("rtf escape спецсимволы", app._rtf_escape("a\\b{c}d"),
      "a\\\\b\\{c\\}d")
check("rtf escape перенос строки", app._rtf_escape("раз\nдва"),
      "\\'f0\\'e0\\'e7\\par \\'e4\\'e2\\'e0")
check("rtf escape кириллица (cp1251 hex)", app._rtf_escape("Привет"),
      "\\'cf\\'f0\\'e8\\'e2\\'e5\\'f2")
check("rtf escape латиница без изменений", app._rtf_escape("abc 123"), "abc 123")
check("rtf escape символ вне cp1251 → \\u+?",
      app._rtf_escape("\U0001F600"),
      "\\u-10179?\\'3f\\u-8704?\\'3f")

# _write_transcript_rtf: тот же текст, что и в TXT (ссылка на видео
# первой строкой, далее текст без таймкодов по ~80 символов), чистый
# ASCII (кириллица в \u-эскейпах — открывается в Word на любой локали)
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp_test.rtf")
p_txt = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp_test2.txt")
url = "https://vkvideo.ru/video-127193987_456239586"
app._write_transcript_rtf(p, url, long_text)
app._write_transcript_txt(p_txt, url, long_text)
raw = io.open(p, "rb").read()
check("rtf заголовок", raw.startswith(b"{\\rtf1"), True)
check("rtf закрыт скобкой", raw.rstrip(b"\r\n").endswith(b"}"), True)
check("rtf чистый ASCII",
      all(b < 128 for b in raw), True)
check("rtf кириллица в cp1251-кодах", b"\\'c2" in raw, True)  # «В» = 0xC2
check("rtf шрифт Calibri", b"Calibri" in raw and b"\\fs22" in raw, True)
check("rtf нет сырой кириллицы в utf-8",
      "Видео".encode("utf-8") not in raw, True)

def _rtf_decode(s):
    """Обратное преобразование для проверки содержимого: \\xhh → символ
    cp1251, \\uN? → юникод-символ, \\par → перенос строки."""
    s = re.sub(r"\\'([0-9a-fA-F]{2})",
               lambda m: bytes([int(m.group(1), 16)]).decode("cp1251"), s)
    s = re.sub(r"\\u(-?\d+)\s*\?", lambda m: chr(int(m.group(1)) % 65536), s)
    s = s.replace("\\'3f", "?")
    s = s.replace("\\par", "\n")
    return s

dec = _rtf_decode(io.open(p, encoding="ascii", newline="").read())
dl = [l for l in dec.replace("\r", "").split("\n")
      if l and not l.startswith("{\\rtf1") and l != "}"]
check("rtf ссылка первой строкой", dl[0] == "Видео: " + url, True)
check("rtf фраза", "Добрый вечер, очень рад вас всех видеть и слышать!" in dec, True)
check("rtf без таймкодов", "0:00" not in dec, True)
check("rtf строки не длиннее 80 символов",
      all(len(l) <= 80 for l in dl), True)
# содержимое совпадает с TXT построчно (то же разбиение текста)
txt_lines = [l for l in io.open(p_txt, encoding="utf-8-sig",
                                newline="").read().replace("\r", "").split("\n") if l]
check("rtf текст совпадает с TXT", dl == txt_lines, True)
os.remove(p)
os.remove(p_txt)

# RTF без ссылки — строки «Видео:» нет
app._write_transcript_rtf(p, "", "Привет, мир!")
dec2 = _rtf_decode(io.open(p, encoding="ascii").read())
check("rtf без ссылки: нет строки «Видео:»", "Видео:" not in dec2, True)
check("rtf без ссылки: текст есть", "Привет, мир!" in dec2, True)
os.remove(p)

# _write_transcript_html: плеер, кликабельные таймкоды, экранирование,
# ссылка на страницу видео
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp_test.html")
url = "https://vkvideo.ru/video-127193987_456239586"
app._write_transcript_html(p, [(0, "Добрый вечер & <друзья>"),
                               (10, "слышать!")], "видео 1.mp4", "Мой <ролик>", url)
h = io.open(p, encoding="utf-8").read()
check("html doctype+charset", h.startswith('<!DOCTYPE html>') and 'charset="utf-8"' in h, True)
check("html плеер video", '<video id="v" controls' in h, True)
import urllib.parse as _up
check("html src ссылка на видео",
      '<source src="' + _up.quote("видео 1.mp4") + '">' in h, True)
check("html кликабельный таймкод", 'onclick="go(10)"' in h and ">0:10</a>" in h, True)
check("html экранированный текст", "Добрый вечер &amp; &lt;друзья&gt;" in h, True)
check("html экранированный заголовок", "Мой &lt;ролик&gt;" in h, True)
check("html функция go", "function go(t)" in h and "v.currentTime = t" in h, True)
check("html ссылка на видео", 'href="' + url + '"' in h and "Видео:" in h, True)

# аудиофайл → плеер audio
app._write_transcript_html(p, [(0, "привет")], "запись.mp3", "Аудио")
h2 = io.open(p, encoding="utf-8").read()
check("html плеер audio для mp3", "<audio id=\"v\" controls" in h2, True)
os.remove(p)

# _stt_local_model_dir: поиск папки модели поставки
# 1) папка без model.bin → None (подменяем список папок поиска)
orig_dirs = app._stt_app_dirs
app._stt_app_dirs = lambda: [os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                          "models")]
check("local_model_dir: пустая папка → None",
      app._stt_local_model_dir("small") is None, True)
# 2) создаём корректную папку модели — теперь находится
fake = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "models", "faster-whisper-small")
os.makedirs(fake, exist_ok=True)
io.open(os.path.join(fake, "model.bin"), "wb").write(b"x")
io.open(os.path.join(fake, "config.json"), "w").write("{}")
check("local_model_dir найдена (после создания)",
      os.path.normpath(app._stt_local_model_dir("small") or "") ==
      os.path.normpath(fake), True)
shutil.rmtree(os.path.dirname(os.path.abspath(__file__)) and fake,
              ignore_errors=True)
app._stt_app_dirs = orig_dirs
# 3) реальная папка поставки (C:\GiVideo\models) находится
found = app._stt_local_model_dir("small")
check("local_model_dir: реальная папка поставки найдена",
      bool(found) and os.path.isfile(os.path.join(found, "model.bin")), True)

print()
if failures:
    print("ИТОГ: %d ПРОВАЛОВ: %s" % (len(failures), ", ".join(failures)))
    sys.exit(1)
print("ИТОГ: все тесты пройдены")
