# -*- coding: utf-8 -*-
"""Тесты расшифровки речи: время, buckets по 10 секундам, запись TXT."""

import io
import os
import sys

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

# _write_transcript_txt: чистый текст без таймкодов, кодировка (BOM),
# переводы строк Windows
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp_test.txt")
app._write_transcript_txt(p, "Добрый вечер, очень рад вас всех видеть и "
                             "слышать!")
raw = io.open(p, "rb").read()
check("txt BOM (utf-8-sig)", raw.startswith(b"\xef\xbb\xbf"), True)
check("txt переводы строк Windows", b"\r\n" in raw, True)
text = raw.decode("utf-8-sig")
check("txt фраза", "Добрый вечер, очень рад вас всех видеть и слышать!" in text, True)
check("txt без таймкодов", "0:00" not in text and "0:10" not in text, True)
check("txt переносы только Windows", "\r" in text and text.replace("\r\n", "").count("\n") == 0, True)
os.remove(p)

# _html_escape
check("html escape &<>", app._html_escape("a & <b> \"c\""), "a &amp; &lt;b&gt; &quot;c&quot;")
check("html escape юникод", app._html_escape("Привет"), "Привет")

# _write_transcript_html: плеер, кликабельные таймкоды, экранирование
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp_test.html")
app._write_transcript_html(p, [(0, "Добрый вечер & <друзья>"),
                               (10, "слышать!")], "видео 1.mp4", "Мой <ролик>")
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

# аудиофайл → плеер audio
app._write_transcript_html(p, [(0, "привет")], "запись.mp3", "Аудио")
h2 = io.open(p, encoding="utf-8").read()
check("html плеер audio для mp3", "<audio id=\"v\" controls" in h2, True)
os.remove(p)

print()
if failures:
    print("ИТОГ: %d ПРОВАЛОВ: %s" % (len(failures), ", ".join(failures)))
    sys.exit(1)
print("ИТОГ: все тесты пройдены")
print("ИТОГ: все тесты пройдены")
