# -*- coding: utf-8 -*-
"""Тест фрагментов: парсер тайм-кодов, формат имени, реальная вырезка
ffmpeg (без перекодирования и с точной подрезкой)."""
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["PATH"] = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "tools") + os.pathsep + os.environ.get("PATH", "")

import app  # noqa: E402

failures = []
ffmpeg = app.find_ffmpeg()
if ffmpeg == "ffmpeg":
    ffmpeg = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "tools", "ffmpeg.exe")

# --- _parse_timecode
for src, want in [
    ("01:02:03", 3723.0),
    ("2:30", 150.0),
    ("90", 90.0),
    ("1:05.5", 65.5),
    ("0:00:00", 0.0),
    (" 01:02:30 ", 3750.0),
    ("abc", None),
    ("-5", None),
    ("1:2:3:4", None),
    ("", None),
    (None, None),
]:
    got = app._parse_timecode(src)
    if got != want:
        failures.append(f"_parse_timecode({src!r}): {got!r} != {want!r}")

# --- _fmt_tc_file
for src, want in [
    (3723, "01-02-03"),
    (150, "00-02-30"),
    (0, "00-00-00"),
    (3661, "01-01-01"),
]:
    got = app._fmt_tc_file(src)
    if got != want:
        failures.append(f"_fmt_tc_file({src!r}): {got!r} != {want!r}")


def media_duration(path):
    proc = subprocess.run([ffmpeg, "-hide_banner", "-i", path],
                          capture_output=True)
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)",
                  (proc.stderr or b"").decode("utf-8", "ignore"))
    if not m:
        return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


# --- реальная вырезка
tmp = tempfile.mkdtemp(prefix="frag_test_")
try:
    src = os.path.join(tmp, "src.mp4")
    gen = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error",
                          "-f", "lavfi", "-i", "testsrc=duration=6",
                          "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
                          "-c:v", "libx264", "-preset", "ultrafast", "-g", "25",
                          "-c:a", "aac", "-shortest", "-y", src],
                         capture_output=True)
    if gen.returncode != 0 or not os.path.isfile(src):
        failures.append("не удалось сгенерировать тестовое видео")
    else:
        # 1) без перекодирования: 1–3 с
        dst = os.path.join(tmp, "cut_copy.mp4")
        ok = app._cut_fragment(ffmpeg, src, dst, 1.0, 3.0)
        dur = media_duration(dst) if ok else None
        if not ok or dur is None or not (1.0 <= dur <= 3.6):
            failures.append(f"copy 1-3: ok={ok} dur={dur}")

        # 2) точная подрезка: 1–3 с → ~2 с
        dst2 = os.path.join(tmp, "cut_exact.mp4")
        ok = app._cut_fragment(ffmpeg, src, dst2, 1.0, 3.0, exact=True)
        dur = media_duration(dst2) if ok else None
        if not ok or dur is None or not (1.7 <= dur <= 2.3):
            failures.append(f"exact 1-3: ok={ok} dur={dur}")

        # 3) конец не указан — до конца ролика (с 4 с; границы copy-режима
        # округляются до ключевых кадров — допускаем запас)
        dst3 = os.path.join(tmp, "cut_toend.mp4")
        ok = app._cut_fragment(ffmpeg, src, dst3, 4.0, None)
        dur = media_duration(dst3) if ok else None
        if not ok or dur is None or not (1.0 <= dur <= 4.0):
            failures.append(f"copy 4-конец: ok={ok} dur={dur}")

        # 4) несуществующий источник — аккуратный отказ
        if app._cut_fragment(ffmpeg, os.path.join(tmp, "нет_файла.mp4"),
                             os.path.join(tmp, "x.mp4"), 0.0, 1.0):
            failures.append("несуществующий источник: неожиданный успех")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

if failures:
    print("FRAGMENT TEST FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("FRAGMENT TEST PASSED")
