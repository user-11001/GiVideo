# -*- coding: utf-8 -*-
"""Финальная проверка TLS к VK CDN с полным бандлом (certifi + ca_extras)."""

import os
import socket
import ssl

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import certifi  # noqa: E402

combined_path = os.path.join(os.environ["TEMP"], "ca_final_test.pem")
with open(combined_path, "w", encoding="utf-8") as f:
    f.write(open(certifi.where(), encoding="utf-8", errors="ignore").read())
    f.write(open(os.path.join(BASE, "assets", "ca_extras.pem"), encoding="utf-8").read())

ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
ctx.load_verify_locations(cafile=combined_path)

issuers = set()
fails = 0
for attempt in range(6):
    try:
        with socket.create_connection(("vkvd586.okcdn.ru", 443), timeout=10) as sock:
            with ctx.wrap_socket(sock, server_hostname="vkvd586.okcdn.ru") as s:
                cert = s.getpeercert()
        subj = dict(x[0] for x in cert.get("subject", ())).get("commonName")
        issuer = dict(x[0] for x in cert.get("issuer", ())).get("commonName")
        issuers.add(f"{subj} <- {issuer}")
        ok_count = attempt + 1
        print(f"attempt {attempt}: OK {subj} <- {issuer}")
    except Exception as e:
        fails += 1
        print(f"attempt {attempt}: FAIL {e}")

print("Итог: успешно", ok_count - fails, "/ 6; варианты цепочек:", len(issuers))
print("TLS FINAL", "PASSED" if fails == 0 else "FAILED")
