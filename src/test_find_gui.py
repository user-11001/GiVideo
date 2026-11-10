# -*- coding: utf-8 -*-
"""E2E-тест «найти рандомный» в GUI (test_hook run_gui + настоящий mainloop):

1. ставим галочку -> поиск в фоне -> живой прокси вписан в IP/Порт,
   «Использовать» включен, поля активны, галочка поиска снята;
2. повторный поиск, когда все варианты мёртвые -> честное сообщение
   в статусе, галочка поиска вернулась в обычное состояние."""

import socket
import sys
import os
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import app  # noqa: E402

failures = []


def check(name, got, want):
    if got == want:
        print("OK  %s" % name)
    else:
        failures.append(name)
        print("FAIL %s: got %r, want %r" % (name, got, want))


# локальный живой SOCKS5: отвечает 05 00 на приветствие
srv = socket.socket()
srv.bind(("127.0.0.1", 0))
srv.listen(4)


def fake_socks():
    while True:
        try:
            conn, _ = srv.accept()
        except OSError:
            return
        try:
            if conn.recv(16) == b"\x05\x01\x00":
                conn.sendall(b"\x05\x00")
            conn.close()
        except OSError:
            pass


threading.Thread(target=fake_socks, daemon=True).start()
lip, lport = srv.getsockname()

real_fetch, real_alive = app._fetch_free_socks5, app._socks5_alive
LIST = {
    "first": [("10.10.10.10", "1", "DE"), (lip, str(lport), "NL")],  # наш живой
    "second": [("10.10.10.10", "1", "DE")],                          # все мёртвые
}
app._socks5_alive = real_alive  # рукопожатие — настоящее


def hook(root, a):
    deadline = [0.0]

    def poll(success_phase):
        """Ждёт завершения поиска (галочка снята), потом проверки."""
        if time.time() > deadline[0]:
            failures.append("фаза %s: поиск не завершился за 15 с" % success_phase)
            root.quit()
            return
        if a.proxy_find_var.get():
            root.after(100, lambda: poll(success_phase))
            return
        if success_phase == 1:
            check("успех: IP вписан", a.proxy_ip_var.get(), lip)
            check("успех: Порт вписан", a.proxy_port_var.get(), str(lport))
            check("успех: «Использовать» включен", a.proxy_enabled_var.get(), True)
            check("успех: поля IP/Порт активны",
                  str(a.proxy_ip_entry.cget("state")), "normal")
            check("успех: галочка поиска доступна",
                  str(a.proxy_find_check.cget("state")), "normal")
            check("успех: логин/пароль очищены",
                  (a.proxy_login_var.get(), a.proxy_pass_var.get()), ("", ""))
            check("успех: статус", "Найден бесплатный прокси" in a.status_var.get(), True)
            # --- фаза 2: все варианты мёртвые
            app._fetch_free_socks5 = lambda timeout=20: LIST["second"]
            a.proxy_find_var.set(True)
            a._proxy_find_toggled()
            deadline[0] = time.time() + 15
            root.after(100, lambda: poll(2))
        else:
            check("неудача: галочка поиска доступна",
                  str(a.proxy_find_check.cget("state")), "normal")
            check("неудача: поля не тронуты", a.proxy_ip_var.get(), lip)
            check("неудача: статус", "не удалось" in a.status_var.get(), True)
            root.quit()

    def scenario():
        app._fetch_free_socks5 = lambda timeout=20: LIST["first"]
        a.proxy_find_var.set(True)
        a._proxy_find_toggled()
        check("старт: галочка заблокирована на время поиска",
              str(a.proxy_find_check.cget("state")), "disabled")
        deadline[0] = time.time() + 15
        root.after(100, lambda: poll(1))

    root.after(150, scenario)
    root.mainloop()  # тестовый mainloop: run_gui() сам вызовет destroy


try:
    app.run_gui(test_hook=hook)
    print("HOOK DONE")
except Exception:
    import traceback
    traceback.print_exc()
    sys.exit(1)
finally:
    app._fetch_free_socks5 = real_fetch
    srv.close()

print()
if failures:
    print("ИТОГ: %d ПРОВАЛОВ: %s" % (len(failures), ", ".join(failures)))
    sys.exit(1)
print("ИТОГ: все тесты пройдены")
