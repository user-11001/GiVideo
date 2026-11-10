# -*- coding: utf-8 -*-
"""Тест прокси: сборка адреса из полей (IP/Порт/Логин/Пароль),
состояния чекбокса и полей, отказ при неверных данных."""
import os
import sys
import tkinter.messagebox

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
tkinter.messagebox.showerror = lambda *a, **k: None

import app  # noqa: E402

failures = []

# 1) сборка адреса прокси
for enabled, ip, port, login, pwd, want, want_err in [
    (False, "1.2.3.4", "1080", "", "", None, None),            # выключен
    (True, "1.2.3.4", "1080", "", "", "socks5://1.2.3.4:1080", None),
    (True, "1.2.3.4", "1080", "user", "pass",
     "socks5://user:pass@1.2.3.4:1080", None),
    (True, "", "1080", "", "", None, "IP"),                     # нет IP
    (True, "1.2.3.4", "", "", "", None, "порт"),                # нет порта
    (True, "1.2.3.4", "99999", "", "", None, "порт"),           # неверный порт
    (True, "1.2.3.4", "abc", "", "", None, "порт"),
]:
    got, err = app._build_proxy_url(enabled, ip, port, login, pwd)
    if got != want:
        failures.append(f"_build_proxy_url({enabled!r}, {ip!r}, {port!r}): "
                        f"{got!r} != {want!r}")
    if (err is None) != (want_err is None):
        failures.append(f"_build_proxy_url({enabled!r}, {ip!r}, {port!r}): "
                        f"err={err!r}, ожидалось {'есть' if want_err else 'нет'}")

# авторизация URL-кодируется
got, _ = app._build_proxy_url(True, "1.2.3.4", "1080", "user@x", "p:ss")
if got != "socks5://user%40x:p%3Ass@1.2.3.4:1080":
    failures.append(f"auth-кодирование: {got!r}")


# 2) GUI: чекбокс и поля
def hook(root, a):
    st = lambda w: str(w.cget("state"))

    # старт: чекбокс выключен, поля погашены; глаз — приглушённый
    # (кнопка НЕ disabled: Tk клеткует изображения на disabled-кнопках)
    if a.proxy_enabled_var.get() is not False:
        failures.append("старт: чекбокс прокси включён")
    for name, w in (("IP", a.proxy_ip_entry), ("Порт", a.proxy_port_entry),
                    ("Логин", a.proxy_login_entry), ("Пароль", a.proxy_pass_entry)):
        if st(w) != "disabled":
            failures.append(f"старт: поле {name}={st(w)}")
    if str(a.proxy_eye_btn.cget("cursor")) != "arrow":
        failures.append("старт: глаз cursor=%r, ожидалась arrow"
                        % a.proxy_eye_btn.cget("cursor"))

    # включаем чекбокс — поля активны, глаз — со «рукой»
    a.proxy_enabled_var.set(True)
    a._proxy_toggled()
    for name, w in (("IP", a.proxy_ip_entry), ("Порт", a.proxy_port_entry),
                    ("Логин", a.proxy_login_entry), ("Пароль", a.proxy_pass_entry)):
        if st(w) != "normal":
            failures.append(f"включён: поле {name}={st(w)}")
    if str(a.proxy_eye_btn.cget("cursor")) != "hand2":
        failures.append("включён: глаз cursor=%r, ожидалась hand2"
                        % a.proxy_eye_btn.cget("cursor"))

    # глаз: показ/скрытие пароля
    a.proxy_pass_var.set("secret")
    a._toggle_pass_visibility()
    if str(a.proxy_pass_entry.cget("show")) != "":
        failures.append(f"глаз: пароль не показан: show={a.proxy_pass_entry.cget('show')!r}")
    a._toggle_pass_visibility()
    if str(a.proxy_pass_entry.cget("show")) != "*":
        failures.append(f"глаз: пароль не скрыт: show={a.proxy_pass_entry.cget('show')!r}")

    # Ctrl+V по keycode в поле логина (русская раскладка — keycode 86)
    root.clipboard_clear()
    root.clipboard_append("https://paste.test/link")
    a.proxy_login_var.set("")
    import types
    fake = types.SimpleNamespace(keycode=0x56, state=0x4, char="v",
                                 widget=a.proxy_login_entry)
    a._entry_shortcuts(fake)
    if a.proxy_login_var.get() != "https://paste.test/link":
        failures.append(f"Ctrl+V в логин по keycode: {a.proxy_login_var.get()!r}")

    # выключаем — поля снова погашены
    a.proxy_enabled_var.set(False)
    a._proxy_toggled()
    for name, w in (("IP", a.proxy_ip_entry), ("Порт", a.proxy_port_entry)):
        if st(w) != "disabled":
            failures.append(f"выключен: поле {name}={st(w)}")


app.run_gui(test_hook=hook)

if failures:
    print("PROXY TEST FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("PROXY TEST PASSED")
