# -*- coding: utf-8 -*-
"""Тест докачки после обрыва соединения (эффект сна/сбоя сети).

Локальный сервер отдаёт 30 МБ, после ~8 МБ обрывает соединение и
«умирает» на 4 с. С настройками приложения (10 повторов, пауза 5 с)
загрузка должна восстановиться АВТОМАТИЧЕСКИ в этом же запуске
(Range-докачка с места остановки), файл — бит-в-бит с оригиналом."""
import hashlib
import http.server
import os
import shutil
import socketserver
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["PATH"] = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "tools") + os.pathsep + os.environ.get("PATH", "")

import app  # noqa: E402

failures = []
TMP = os.path.join(os.environ["TEMP"], "resume_test")
shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(os.path.join(TMP, "out"), exist_ok=True)

SRC = os.path.join(TMP, "big.bin")
SIZE = 30 * 1024 * 1024
data = os.urandom(SIZE)
MD5 = hashlib.md5(data).hexdigest()
URL = "http://127.0.0.1:8766/big.bin"

state = {"served_initial": 0, "dead_until": 0.0, "ranges": []}


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        if time.time() < state["dead_until"]:
            self.close_connection = True  # «сон»: соединения не принимаются
            return
        rng = self.headers.get("Range")
        start = 0
        if rng and rng.startswith("bytes="):
            try:
                start = int(rng.split("=")[1].split("-")[0])
            except Exception:
                start = 0
        if rng:
            state["ranges"].append(start)
        self.send_response(206 if start else 200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Range", f"bytes {start}-{SIZE - 1}/{SIZE}")
        self.send_header("Content-Length", str(SIZE - start))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        pos = start
        while pos < SIZE:
            if time.time() < state["dead_until"]:
                self.close_connection = True  # обрыв посреди отдачи
                return
            chunk = data[pos:pos + 262144]
            try:
                self.wfile.write(chunk)
            except Exception:
                self.close_connection = True
                return
            pos += len(chunk)
            if not rng:
                state["served_initial"] += len(chunk)
                if state["served_initial"] > 8 * 1024 * 1024 and state["dead_until"] == 0:
                    state["dead_until"] = time.time() + 4  # «сон» на 4 с
                    self.close_connection = True
                    return
            time.sleep(0.02)


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


srv = Server(("127.0.0.1", 8766), Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()

out_dir = os.path.join(TMP, "out")
base_opts = {
    "quiet": True, "no_warnings": True, "noprogress": True,
    "outtmpl": {"default": os.path.join(out_dir, "video.%(ext)s")},
    "retries": 10, "fragment_retries": 10,
    "retry_sleep_functions": {"http": 5.0, "fragment": 5.0},
    "socket_timeout": 30,
}

err = None
t0 = time.time()
try:
    app.run_ydl(URL, base_opts, download=True)
except Exception as e:
    err = e
took = time.time() - t0

if err:
    failures.append(f"автовосстановление не сработало: {type(err).__name__}: {str(err)[:200]}")

final = None
for f in os.listdir(out_dir):
    p = os.path.join(out_dir, f)
    if not f.endswith(".part") and os.path.getsize(p) > 0:
        final = p
if not final:
    failures.append("итоговый файл не найден")
elif hashlib.md5(open(final, "rb").read()).hexdigest() != MD5:
    failures.append("контрольная сумма не совпала")
if 8388608 not in state["ranges"]:
    failures.append(f"докачка не с места остановки: Range-запросы {state['ranges']!r}")
if took > 30:
    failures.append(f"слишком долго: {took:.1f}с")

print(f"время: {took:.1f}с, Range-докачка: {state['ranges']!r}")
print("файл:", final)
srv.shutdown()
shutil.rmtree(TMP, ignore_errors=True)

if failures:
    print("RESUME TEST FAILED:")
    for f in failures:
        print("  -", f)
    sys.exit(1)
print("RESUME TEST PASSED")
