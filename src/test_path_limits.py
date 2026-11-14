# -*- coding: utf-8 -*-
"""Тесты бюджета пути: имена файлов/папок не должны доводить полный путь
до лимита Windows MAX_PATH 260 (Ошибка [Errno 2] на «…part-Frag1.part»,
ролик vkvideo.ru/video-242410185_456239109, v4.6)."""

import os
import shutil
import sys

sys.stdout.reconfigure(errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app  # noqa: E402

failures = []


def check(name, got, want=True):
    if got == want:
        print("OK  %s" % name)
    else:
        failures.append(name)
        print("FAIL %s: got %r, want %r" % (name, got, want))


# реальный случай пользователя: длинное название + подпапка того же имени
TITLE = ("English File 4thEd Intermediate Practical English "
         "ep.1 Reacting to what people say listen and check")
assert len(TITLE) == 99, len(TITLE)
downloads = r"C:\Users\user\Downloads"          # 24 символа
sub = os.path.join(downloads, TITLE)            # 123 символа
# суффикс yt-dlp: «.fdash_ondemand-video_low.mp4.part-Frag1.part» = 46
SUFFIX = ".fdash_ondemand-video_low.mp4.part-Frag1.part"
assert len(SUFFIX) == 45, len(SUFFIX)

# до исправления: путь 268 > 260 — та самая ошибка
check("до исправления путь превышал лимит",
      len(sub) + 1 + len(TITLE) + len(SUFFIX) > 260, True)

# после исправления
cap = app._dir_name_cap(downloads)
check("предел имени подпапки из Downloads", 40 <= cap <= 180, True)
sub2 = os.path.join(downloads, TITLE[:cap])
fitted = app._fit_name(TITLE, sub2)
full = len(sub2) + 1 + len(fitted) + len(SUFFIX)
check("после исправления путь с суффиксом ≤ 250", full <= app._PATH_LIMIT, True)
print("    подпапка %d + файл %d + суффикс %d = %d" %
      (len(sub2), len(fitted), len(SUFFIX), full))

# _fit_name: короткое имя не меняется
check("fit_name короткое имя", app._fit_name("видео", downloads), "видео")
# длинное имя обрезается по бюджету
long_name = "а" * 300
f = app._fit_name(long_name, downloads)
check("fit_name длинное имя по бюджету",
      len(f), app._PATH_LIMIT - len(downloads) - 1 - app._PATH_RESERVE)
# бюджет меньше floor → floor (папка сама длиннее лимита — путь не спасти
# обрезкой имени, floor лишь сохраняет пригодное имя файла)
deep = os.path.join(downloads, *["папка" * 8] * 12)   # очень длинный путь
f2 = app._fit_name(long_name, deep)
check("fit_name не короче floor", len(f2) == 40, True)
# хвостовые точки/пробелы после обрезки убираются
name_dots = "б" * 300 + ". . "
f3 = app._fit_name(name_dots, downloads)
check("fit_name убирает хвостовые точки/пробелы", f3.endswith((".", " ")), False)
# резерв поменьше для расшифровок
f4 = app._fit_name(TITLE, sub, reserve=30)
check("fit_name с reserve=30 — путь расшифровки ≤ 250",
      len(sub) + 1 + len(f4) + len(" (расшифровка).html") <= 250, True)

# _safe_filename с max_len
check("safe_filename обрезает и чистит хвост",
      app._safe_filename("т" * 200 + ". ", max_len=100),
      "т" * 100)
check("safe_filename без max_len — как раньше",
      app._safe_filename("т" * 200), "т" * 180)

# _rename_with_index: переименование не должно доводить путь до лимита
tmp = os.path.join(os.path.expandvars(r"%TEMP%"), "gv46_path_test")
shutil.rmtree(tmp, ignore_errors=True)
os.makedirs(tmp)
src = os.path.join(tmp, "видео.mp4")
open(src, "wb").close()
newp = app._rename_with_index(tmp, src, "01 - ", TITLE)
check("rename_with_index: файл переименован",
      os.path.basename(newp).startswith("01 - "), True)
check("rename_with_index: путь с суффиксом ≤ 250",
      len(tmp) + 1 + len(os.path.splitext(os.path.basename(newp))[0])
      + len(SUFFIX) <= app._PATH_LIMIT, True)

# _rename_dir: имя папки в пределах _dir_name_cap
pl_dir = os.path.join(tmp, "плейлист")
os.makedirs(pl_dir)
item = os.path.join(pl_dir, "01 - старое")
os.makedirs(item)
newd = app._rename_dir(item, "01 - " + TITLE)
check("rename_dir: длина имени папки ≤ предела",
      len(os.path.basename(newd)) <= app._dir_name_cap(pl_dir), True)
shutil.rmtree(tmp, ignore_errors=True)

print()
if failures:
    print("ИТОГ: %d ПРОВАЛОВ: %s" % (len(failures), ", ".join(failures)))
    sys.exit(1)
print("ИТОГ: все тесты пройдены")
