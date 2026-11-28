# -*- coding: utf-8 -*-
"""Тесты перевода речи (v5.0 beta): чанки, парсер ответа, _tr_google
с подменой сети (без реальных запросов), HTML-плеер во вложенной папке."""

import io
import os
import sys
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app  # noqa: E402

failures = []


def check(name, got, want=True):
    if got == want:
        print("OK  %s" % name)
    else:
        failures.append(name)
        print("FAIL %s: got %r, want %r" % (name, got, want))


# список языков перевода
check("TR_LANGS: 8 языков", len(app._TR_LANGS), 8)
check("TR_LANGS: ключевые коды",
      [app._TR_LANGS[l] for l in ("Русский", "Английский", "Китайский",
                                  "Японский")], ["ru", "en", "zh", "ja"])
check("TR_LANGS: коды уникальны",
      len(set(app._TR_LANGS.values())), len(app._TR_LANGS))

# _tr_chunks: пустой, короткий, длинный
check("chunks: пустой текст", app._tr_chunks(""), [])
check("chunks: короткий текст — один кусок",
      app._tr_chunks("Привет мир"), ["Привет мир"])
long_lines = ["строка %03d %s" % (i, "х" * 60) for i in range(100)]
chunks = app._tr_chunks("\n".join(long_lines), limit=1000)
check("chunks: все куски ≤ лимита", all(len(c) <= 1000 for c in chunks), True)
check("chunks: ничего не потеряно",
      "\n".join(chunks).split("х") == "\n".join(long_lines).split("х"), True)
huge = "а" * 3000
chunks2 = app._tr_chunks(huge, limit=1000)
check("chunks: сверхдлинная строка режется жёстко",
      chunks2, ["а" * 1000, "а" * 1000, "а" * 1000])
check("chunks: дефолтный лимит", app._TR_CHUNK, 4000)

# _tr_parse_response: ответ gtx
raw = ('[[["Здравствуйте и привет","Hello and hi",null,null,10],'
       '["как дела","how are you",null,null,10]],null,"en"]')
check("parse: склейка сегментов",
      app._tr_parse_response(raw.encode("utf-8")),
      "Здравствуйте и приветкак дела")
try:
    app._tr_parse_response(b'{"error": 1}')
    check("parse: неожиданный формат → ValueError", False, True)
except ValueError:
    check("parse: неожиданный формат → ValueError", True, True)

# _tr_google с подменой urlopen: три куска → три запроса, склейка по порядку
calls = []


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_urlopen(req, timeout=None):
    calls.append(req)
    body = urllib.parse.parse_qs(req.data.decode("utf-8"))["q"][0]
    payload = [[["<ru>%s</ru>" % body, body, None, None, 10]], None, "ja"]
    return FakeResp(__import__("json").dumps(payload).encode("utf-8"))


real_urlopen = urllib.request.urlopen
urllib.request.urlopen = fake_urlopen
try:
    text = "\n".join("предложение %d." % i for i in range(1, 61))  # ~1 КБ
    got = app._tr_google(text, "ru", src="auto", cancel=lambda: False)
finally:
    urllib.request.urlopen = real_urlopen
check("google: один запрос для короткого текста", len(calls), 1)
check("google: текст распарсен", "<ru>" in got, True)
check("google: URL содержит целевой язык",
      "tl=ru" in calls[0].full_url and "client=gtx" in calls[0].full_url, True)

# отменa между кусками: второй кусок не запрашивается
calls.clear()
urllib.request.urlopen = fake_urlopen
try:
    long_text = "\n".join("строка %04d %s" % (i, "б" * 80)
                          for i in range(200))  # > лимита → несколько кусков
    n_chunks = len(app._tr_chunks(long_text))
    state = {"n": 0}

    def cancel_after_first():
        state["n"] += 1
        return state["n"] > 1

    try:
        app._tr_google(long_text, "en", cancel=cancel_after_first)
        check("google: отмена поднимает исключение", False, True)
    except Exception:
        check("google: отмена поднимает исключение", True, True)
    check("google: после отмены запросов меньше кусков", len(calls) < n_chunks,
          True)
    check("google: был ровно один запрос до отмены", len(calls), 1)
finally:
    urllib.request.urlopen = real_urlopen

# HTML во вложенной папке: плеер ссылается на ролик на папку выше
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp_tr.html")
app._write_transcript_html(p, [(0, "привет")], "видео 1.mp4", "Ролик",
                           "https://vkvideo.ru/video-1_2", up=True)
h = io.open(p, encoding="utf-8").read()
check("html up=True: src='../...'",
      '<source src="' + __import__("urllib.parse", fromlist=["quote"])
      .quote("../видео 1.mp4") + '">' in h, True)
app._write_transcript_html(p, [(0, "привет")], "видео 1.mp4", "Ролик")
h2 = io.open(p, encoding="utf-8").read()
check("html up=False (как раньше): src без ../",
      '"../' not in h2.split("<source")[1].split('">')[0], True)
os.remove(p)

print()
if failures:
    print("ИТОГ: %d ПРОВАЛОВ: %s" % (len(failures), ", ".join(failures)))
    sys.exit(1)
print("ИТОГ: все тесты пройдены")
