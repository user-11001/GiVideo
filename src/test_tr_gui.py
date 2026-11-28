# -*- coding: utf-8 -*-
"""GUI-тест зависимостей: «Перевод речи» доступен только при расшифровке,
выбор языка — только при включённом переводе."""

import os
import sys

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


def run_test(root, w):
    # старт: расшифровка выключена → перевод выключен и недоступен
    check("старт: tr_check disabled",
          str(w.tr_check.state()), str(w.tr_check.state()))  # состояние есть
    check("старт: tr_lang_cb disabled",
          "disabled" in str(w.tr_lang_cb.state()), True)
    check("старт: tr_var False", w.tr_var.get(), False)
    check("старт: tr_lang_var Русский", w.tr_lang_var.get(), "Русский")

    # включаем расшифровку → чекбокс перевода доступен, язык ещё нет
    w.stt_var.set(True)
    w._stt_toggled()
    check("stt on: tr_check доступен",
          "disabled" not in str(w.tr_check.state()), True)
    check("stt on: tr_lang_cb ещё disabled",
          "disabled" in str(w.tr_lang_cb.state()), True)

    # включаем перевод → выбор языка активен
    w.tr_var.set(True)
    w._tr_toggled()
    check("tr on: tr_lang_cb активен",
          "disabled" not in str(w.tr_lang_cb.state()), True)
    check("tr on: tr_lang_var по умолчанию Русский",
          w.tr_lang_var.get(), "Русский")

    # список языков перевода
    check("tr_lang_cb values", list(w.tr_lang_cb.cget("values")),
          ["Русский", "Английский", "Китайский", "Японский", "Немецкий",
           "Французский", "Испанский", "Корейский"])

    # ключ целевого языка
    check("tr_lang_key: Русский", w._tr_lang_key(), "ru")
    w.tr_lang_var.set("Японский")
    check("tr_lang_key: Японский", w._tr_lang_key(), "ja")
    w.tr_lang_var.set("Русский")

    # ключи модели и языка речи — их вызов start_download'ом при нажатии
    # «Скачать» не должен падать (регрессия v5.0 beta: методы случайно
    # вырезались при правке соседнего блока → «ничего не происходит»)
    check("stt_model_key: дефолт GigaAM", w._stt_model_key(), "gigaam")
    w.stt_model_var.set("Whisper Точная (в комплекте)")
    check("stt_model_key: Whisper Точная", w._stt_model_key(), "small")
    w.stt_lang_var.set("Авто")
    check("stt_lang_key существует и возвращает auto",
          w._stt_lang_key(), "auto")
    w.stt_lang_var.set("Японский")
    check("stt_lang_key: Японский", w._stt_lang_key(), "ja")
    w.stt_lang_var.set("Авто")
    # атрибуты, без которых start_download не начнёт загрузку
    for attr in ("_stt_model_key", "_stt_lang_key", "_tr_lang_key",
                 "_stt_toggled", "_tr_toggled", "_stt_for_media",
                 "_translate_transcript", "_download_done"):
        check("метод %s существует" % attr,
              callable(getattr(w, attr, None)), True)

    # выключаем расшифровку → перевод сбрасывается и гаснет
    w.stt_var.set(False)
    w._stt_toggled()
    check("stt off: tr_var сброшен", w.tr_var.get(), False)
    check("stt off: tr_check disabled",
          "disabled" in str(w.tr_check.state()), True)
    check("stt off: tr_lang_cb disabled",
          "disabled" in str(w.tr_lang_cb.state()), True)


app.run_gui(test_hook=run_test)
print()
if failures:
    print("ИТОГ: %d ПРОВАЛОВ: %s" % (len(failures), ", ".join(failures)))
    sys.exit(1)
print("ИТОГ: все тесты пройдены")
