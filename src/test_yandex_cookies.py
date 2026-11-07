# -*- coding: utf-8 -*-
"""Тест поддержки Яндекс Браузера в поле «Cookies браузера».

Создаёт синтетический профиль Яндекса (Chromium-совместимый: Cookies SQLite
+ Local State) во временной папке и проверяет: хук yt-dlp установлен,
браузер обнаруживается, cookies загружаются движком, GUI показывает пункт.
"""

import base64
import ctypes
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from ctypes import wintypes

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import app  # noqa: E402
import yt_dlp  # noqa: E402

failures = []


def dpapi_protect(data):
    """Шифрует данные через Windows DPAPI (как Chromium делает с ключом)."""

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()
    ok = ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out))
    if not ok:
        raise OSError("CryptProtectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


# --- синтетический профиль Яндекс Браузера
root = tempfile.mkdtemp(prefix="yandex_test_")
user_data = os.path.join(root, "Yandex", "YandexBrowser", "User Data")
profile = os.path.join(user_data, "Default")
os.makedirs(profile, exist_ok=True)

db = sqlite3.connect(os.path.join(profile, "Cookies"))
db.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
db.execute("INSERT INTO meta VALUES ('version', '16')")
db.execute("""CREATE TABLE cookies (
    host_key TEXT, name TEXT, value TEXT, encrypted_value BLOB,
    path TEXT, expires_utc INTEGER, secure INTEGER)""")
db.execute("INSERT INTO cookies VALUES ('.dzen.ru', 'Session_id', 'yandex-test-123', X'', '/', 41024448000000000, 1)")
db.commit()
db.close()

# Local State с настоящим DPAPI-ключом (формат Chromium: 'DPAPI' + защищённый блоб)
v10_key = os.urandom(32)
encrypted_key = base64.b64encode(b"DPAPI" + dpapi_protect(v10_key)).decode("ascii")
with open(os.path.join(user_data, "Local State"), "w", encoding="utf-8") as fh:
    json.dump({"os_crypt": {"encrypted_key": encrypted_key}}, fh)

os.environ["LOCALAPPDATA"] = root  # браузеры ищутся только здесь


def hook(a_root, a):
    values = list(a.cookies_cb.cget("values"))
    if "Яндекс Браузер" not in values:
        failures.append(f"GUI: в списке нет «Яндекс Браузер»: {values!r}")
    a.cookies_var.set("Яндекс Браузер")
    if a._selected_browser() != "yandex":
        failures.append(f"GUI: _selected_browser={a._selected_browser()!r}")


try:
    # 1) хук установлен: yt-dlp знает про yandex
    from yt_dlp import cookies as _c
    if "yandex" not in _c.SUPPORTED_BROWSERS:
        failures.append("yt-dlp: 'yandex' нет в SUPPORTED_BROWSERS")

    # 2) браузер обнаруживается
    detected = app.detect_browsers()
    if "yandex" not in detected:
        failures.append(f"detect_browsers: {detected!r}")

    # 3) cookies загружаются движком через cookiesfrombrowser
    ydl = yt_dlp.YoutubeDL({"cookiesfrombrowser": ("yandex", None, None, None),
                            "quiet": True, "no_warnings": True})
    names = {c.name for c in ydl.cookiejar}
    if "Session_id" not in names:
        failures.append(f"cookiesfrombrowser: cookie не загружен, в банке: {sorted(names)!r}")
    got = next((c for c in ydl.cookiejar if c.name == "Session_id"), None)
    if got is not None and (got.value != "yandex-test-123" or got.domain != ".dzen.ru"):
        failures.append(f"cookiesfrombrowser: содержимое неверное: {got!r}")

    # 4) GUI-список и проброс в скачивание
    app.run_gui(test_hook=hook)
finally:
    os.environ["LOCALAPPDATA"] = os.path.expandvars("%LOCALAPPDATA%")
    shutil.rmtree(root, ignore_errors=True)

if failures:
    print("YANDEX COOKIES TEST FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("YANDEX COOKIES TEST PASSED")
