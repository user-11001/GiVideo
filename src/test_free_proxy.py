# -*- coding: utf-8 -*-
"""Тесты «найти рандомный»: разбор списка, SOCKS5-проверка, подбор."""

import socket
import sys
import os
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
import app  # noqa: E402

failures = []


def check(name, got, want):
    if got == want:
        print("OK  %s" % name)
    else:
        failures.append(name)
        print("FAIL %s: got %r, want %r" % (name, got, want))


# --- _parse_geonode: фильтр запрещённых стран, битые строки, сортировка по upTime
SAMPLE = {"data": [
    {"ip": "1.1.1.1", "port": "1080", "country": "DE", "upTime": 50},
    {"ip": "2.2.2.2", "port": 99999, "country": "DE", "upTime": 99},   # порт вне диапазона
    {"ip": "3.3.3.3", "port": "abc", "country": "US", "upTime": 10},   # порт не число
    {"ip": "", "port": "80", "country": "US", "upTime": 10},           # нет IP
    {"ip": "4.4.4.4", "port": "1080", "country": "UA", "upTime": 90},  # Украина
    {"ip": "5.5.5.5", "port": "1080", "country": "PL", "upTime": 90},  # Польша
    {"ip": "6.6.6.6", "port": "1080", "country": "CN", "upTime": 90},  # Китай
    {"ip": "7.7.7.7", "port": "1080", "country": "IQ", "upTime": 90},  # Ирак
    {"ip": "8.8.8.8", "port": "1080", "country": "IR", "upTime": 90},  # Иран
    {"ip": "9.9.9.9", "port": "1080", "country": "KP", "upTime": 90},  # КНДР
    {"ip": "10.10.10.10", "port": "1080", "country": "TM", "upTime": 90},  # Туркменистан
    {"ip": "11.11.11.11", "port": "7497", "country": "RU", "upTime": 80},
    {"ip": "12.12.12.12", "port": "1080", "country": None, "upTime": 0},
]}
got = app._parse_geonode(SAMPLE)
check("parse: только разрешённые, сортировка по upTime",
      got, [("11.11.11.11", "7497", "RU"), ("1.1.1.1", "1080", "DE"),
            ("12.12.12.12", "1080", "")])
check("parse: пустой ответ", app._parse_geonode({}), [])
check("parse: нет ключа data", app._parse_geonode({"data": None}), [])

# --- _socks5_alive: локальные серверы с разным поведением
def _serve_once(resp, port_holder, close_fast=False):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port_holder.append(srv.getsockname()[1])

    def run():
        try:
            conn, _ = srv.accept()
            conn.recv(16)
            if close_fast:
                conn.close()
            else:
                conn.sendall(resp)
                conn.close()
        except OSError:
            pass
        finally:
            srv.close()

    threading.Thread(target=run, daemon=True).start()
    return port_holder[0]


ports = []
p_ok = _serve_once(b"\x05\x00", ports)          # настоящий SOCKS5 «без авторизации»
p_bad = _serve_once(b"\x05\xff", ports)          # требует авторизацию — не подходит
p_junk = _serve_once(b"HTTP/1.1 404", ports)     # не SOCKS5
p_closed = _serve_once(b"", ports, close_fast=True)  # рвёт соединение
time.sleep(0.15)  # даём потокам открыть listen-сокеты

check("alive: SOCKS5 отвечает 05 00", app._socks5_alive("127.0.0.1", p_ok, 3), True)
check("alive: требует авторизацию (05 ff)", app._socks5_alive("127.0.0.1", p_bad, 3), False)
check("alive: отвечает мусором", app._socks5_alive("127.0.0.1", p_junk, 3), False)
check("alive: соединение закрыто", app._socks5_alive("127.0.0.1", p_closed, 3), False)
check("alive: порт не открыт", app._socks5_alive("127.0.0.1", 1, 1), False)

# --- _pick_random_proxy: подменяем источник и проверку
real_fetch, real_alive = app._fetch_free_socks5, app._socks5_alive
CANDS = [("1.1.1.1", "1", "DE"), ("2.2.2.2", "2", "RU"), ("3.3.3.3", "3", "NL")]
try:
    reports = []
    app._fetch_free_socks5 = lambda timeout=20: CANDS
    app._socks5_alive = lambda ip, port, timeout=4.0: ip == "2.2.2.2"
    ip, port, cc = app._pick_random_proxy(report=reports.append)
    check("pick: найден живой из середины", (ip, port, cc), ("2.2.2.2", "2", "RU"))
    if len(reports) >= 1 and "вариантов" in reports[0]:
        print("OK  pick: промежуточные сообщения доходят (%d шт.)" % len(reports))
    else:
        failures.append("pick: report")
        print("FAIL pick: report: %r" % reports)

    app._socks5_alive = lambda ip, port, timeout=4.0: False
    ip, port, why = app._pick_random_proxy()
    check("pick: все мёртвые — причина с числом попыток",
          (ip, port, "3" in why), (None, None, True))

    def boom(timeout=20):
        raise OSError("сеть недоступна")
    app._fetch_free_socks5 = boom
    ip, port, why = app._pick_random_proxy()
    check("pick: источник недоступен",
          (ip, port, "не открылся" in why), (None, None, True))

    app._fetch_free_socks5 = lambda timeout=20: []
    ip, port, why = app._pick_random_proxy()
    check("pick: список пуст", (ip, port, "разрешённых стран" in why), (None, None, True))
finally:
    app._fetch_free_socks5, app._socks5_alive = real_fetch, real_alive

print()
if failures:
    print("ИТОГ: %d ПРОВАЛОВ: %s" % (len(failures), ", ".join(failures)))
    sys.exit(1)
print("ИТОГ: все тесты пройдены")
