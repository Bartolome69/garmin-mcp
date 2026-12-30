"""A stuck request to Garmin, and where a slow screen's time went (Dec 23).

On garminconnect's own client, against sockets on this machine: an address that
never answers a connection used to cost its whole 15 s timeout before the next
was tried, and one that connects and says nothing as long again.

    python tests/hung_request_test.py
"""

from __future__ import annotations

import contextvars
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.update(GARMIN_CONNECT_TIMEOUT_S="0.5", GARMIN_READ_TIMEOUT_S="1")
for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
    os.environ.pop(name, None)

import urllib3.util.connection as urllib3_connection  # noqa: E402
from garminconnect import Garmin  # noqa: E402

from garmin_mcp import session, telemetry, timing  # noqa: E402

failures: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{f' — {detail}' if not ok else ''}")
    if not ok:
        failures.append(name)


class Garminish:
    """Answers each request in turn: "ok", or "hang" (connects, then nothing)."""

    def __init__(self) -> None:
        self.plan: list[str] = []
        self.seen: list[str] = []
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            conn, _ = self.sock.accept()
            threading.Thread(target=self._one, args=(conn,), daemon=True).start()

    def _one(self, conn: socket.socket) -> None:
        while True:
            data = b""
            while b"\r\n\r\n" not in data:
                more = conn.recv(65536)
                if not more:
                    return
                data += more
            self.seen.append(data.split(b" ", 1)[0].decode())
            if (self.plan.pop(0) if self.plan else "ok") == "hang":
                time.sleep(20)
                return
            body = json.dumps({"ok": True}).encode()
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(body) + body)


def silent_address() -> int:
    """A port whose connections are never made: its queue is full, so new ones are dropped."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(0)
    fillers = []
    for _ in range(4):
        filler = socket.socket()
        filler.setblocking(False)
        filler.connect_ex(sock.getsockname())
        fillers.append(filler)
    KEEP.append((sock, fillers))
    return sock.getsockname()[1]


KEEP: list = []
server = Garminish()
dead = silent_address()
addresses = [server.port]


class Resolver:
    """The socket module as urllib3 sees it, the host's addresses being ours."""

    def __getattr__(self, name: str):
        return getattr(socket, name)

    def getaddrinfo(self, *_args, **_kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port)) for port in addresses]


urllib3_connection.socket = Resolver()


def client():
    made = Garmin()
    inner = made.client
    inner._connectapi = "http://garmin.test"
    inner.get_api_headers = lambda: {}
    session.give_up_sooner(made)
    return made


def timed(fn):
    began = time.monotonic()
    try:
        answer = fn()
    except Exception as exc:  # noqa: BLE001 - what it raised is the check
        answer = exc
    return answer, time.monotonic() - began


telemetry.take()
print("a stuck connection")
addresses[:] = [dead, server.port]
answer, took = timed(lambda: client().client.connectapi("/a-service/thing"))
check("an address that doesn't answer is given up on quickly, and the next one asked", answer == {"ok": True} and 0.4 < took < 1.5, f"{answer} {took:.2f}")
addresses[:] = [dead]
before = len(server.seen)
answer, took = timed(lambda: client().client.post("connectapi", "/a-service/thing", json={}))
check("with no address answering, one more try, then the failure", isinstance(answer, Exception) and 1.2 < took < 3, f"{answer} {took:.2f}")
check("and it is counted", telemetry.peek("garmin_retries") == 1, telemetry.peek("garmin_retries"))

print("\na request that connects and hears nothing")
addresses[:] = [server.port]
server.plan, server.seen = ["hang"], []
answer, took = timed(lambda: client().client.connectapi("/a-service/thing"))
check("a read is asked again and answers", answer == {"ok": True} and 0.9 < took < 2.5 and server.seen == ["GET", "GET"], f"{answer} {took:.2f} {server.seen}")
full, session.FULL_READ_S = session.FULL_READ_S, 1.5
server.plan, server.seen = ["hang"], []
answer, took = timed(lambda: client().client.post("connectapi", "/a-service/thing", json={}))
check("a write is never sent twice", isinstance(answer, Exception) and server.seen == ["POST"], f"{answer} {server.seen}")
server.plan, server.seen = ["hang"], []
answer, took = timed(lambda: client().client.connectapi("/activity-service/activity/123"))
check("one activity, which can honestly be slow, keeps the full wait", isinstance(answer, Exception) and server.seen == ["GET"] and took > 1.4, f"{took:.2f} {server.seen}")
session.FULL_READ_S = full

print("\nthe wrapper")
made = client()
wrapped = made.client._run_request
session.give_up_sooner(made)
check("wrapping twice wraps once", made.client._run_request is wrapped)
session.give_up_sooner(object())
check("a client of another shape is left alone", True)

print("\nwhere a slow screen's time went")
check("reads side by side count once", abs(timing.covered([(0, 2), (1, 3), (5, 6)]) - 4) < 1e-9)


def screen() -> tuple[dict, dict]:
    collecting = timing.start()
    server.plan = ["hang"]
    client().client.connectapi("/a-service/thing/98765")
    time.sleep(0.4)
    behind = contextvars.copy_context()
    behind.run(lambda: (timing.leave(), client().client.connectapi("/b-service/behind")))
    return timing.figures(collecting, 2.0), timing.figures(collecting, 1.9)


slow, quick = contextvars.copy_context().run(screen)
check("a slow one names its slowest read by shape, with no id", slow["garmin_slowest"] == "GET /a-service/thing/{id}", slow)
check("and counts reads, the retry and the time on Garmin", slow["garmin_reads"] == 1 and slow["garmin_retries"] == 1 and 0.9 < slow["garmin_s"] < 1.6, slow)
check("the rest is Daash's own", abs(slow["own_s"] + slow["garmin_s"] - 2.0) < 0.05, slow)
check("a quick one says nothing", quick == {}, quick)

print(f"\n{len(failures)} failed" if failures else "\nall checks passed")
sys.exit(1 if failures else 0)
