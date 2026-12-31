"""Memory: bounded maps, sessions let go of their clients, the alert, the profile and the guard.

    python tests/memory_test.py
"""

from __future__ import annotations

import gc
import os
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

tmp = tempfile.mkdtemp()
os.environ["GARMIN_MCP_DB"] = str(Path(tmp) / "memory-test.sqlite3")
from cryptography.fernet import Fernet  # noqa: E402

os.environ["GARMIN_MCP_SECRET"] = Fernet.generate_key().decode()

from garmin_mcp import store  # noqa: E402

store.DB_PATH = Path(os.environ["GARMIN_MCP_DB"])
from garmin_mcp import analytics, hosted, memwatch, support_mail  # noqa: E402
from garmin_mcp import session as session_mod  # noqa: E402
from garmin_mcp.bounded import BoundedDict, BoundedSet  # noqa: E402

real_build_client = session_mod.build_client  # replaced further down

failures: list[str] = []
sent: list[tuple] = []
emails: list[tuple[str, str]] = []
analytics.capture = lambda event, subject=None, properties=None, **_: sent.append((event, properties or {}))
analytics.capture_now = lambda event, subject=None, properties=None, **_: sent.append((event, properties or {}))
support_mail.send_alert = lambda subject, text: emails.append((subject, text)) or True


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{f' — {detail}' if detail else ''}")
    if not ok:
        failures.append(name)


print("maps with a ceiling")
d = BoundedDict(3)
for i in range(5):
    d[f"k{i}"] = i
check("past the limit, the entry written longest ago goes", list(d) == ["k2", "k3", "k4"], str(list(d)))
d["k2"] = 99
d["k5"] = 5
check("writing an entry again keeps it", list(d) == ["k4", "k2", "k5"], str(list(d)))
d.setdefault("k6", []).append(1)
check("setdefault counts as a write", "k6" in d and len(d) == 3 and d["k6"] == [1], str(dict(d)))
d.update({"a": 1, "b": 2})
check("update too", len(d) == 3 and list(d)[-2:] == ["a", "b"])
s = BoundedSet(2)
for x in "abc":
    s.add(x)
check("a set with a ceiling", "a" not in s and "b" in s and "c" in s and len(s) == 2)
check("the server's per-person maps all have one", all(
    isinstance(m, BoundedDict) for m in (hosted._CALLS, hosted._TOUCHED, hosted._PLAN_CALLS, hosted._HELD,
                                         hosted._ATTEMPTS, analytics._FLAGS, analytics._LINKED)))

print("\none set of certificates for every Garmin connection")


def https_server(host: str):
    """A Garmin-like HTTPS server on this machine, and its certificate."""
    import datetime as dt
    import ssl
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
            .sign(key, hashes.SHA256()))
    pem = cert.public_bytes(serialization.Encoding.PEM)
    path = Path(tmp) / f"{host}.pem"
    path.write_bytes(pem + key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption()))

    class Answer(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "11")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

        def log_message(self, *_):
            pass

    class Quiet(ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, *_):
            pass

    server = Quiet(("127.0.0.1", 0), Answer)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(path)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server.server_address[1], pem.decode()


from concurrent.futures import ThreadPoolExecutor  # noqa: E402

import requests  # noqa: E402
import urllib3.connection as urllib3_connection  # noqa: E402

from garmin_mcp import tls  # noqa: E402

for var in ("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
    os.environ.pop(var, None)
port, trusted = https_server("localhost")
other_port, other = https_server("elsewhere.example")


def garmin_client(at: int):
    c = real_build_client(prompt_mfa=lambda: "")
    c.client._connectapi, c.client.di_token = f"https://localhost:{at}", "token"
    c.client._token_expires_soon = lambda: False
    return c


def refused(at: int) -> bool:
    try:
        garmin_client(at).client._run_request("GET", "x/y")
    except requests.exceptions.SSLError:
        return True
    return False


check("a certificate nobody vouches for is still refused", refused(port))
tls.shared_context().load_verify_locations(cadata=trusted + other)
check("and so is one for another host name", refused(other_port))
own_contexts: list[int] = []
real_context = urllib3_connection.create_urllib3_context
urllib3_connection.create_urllib3_context = lambda *a, **k: own_contexts.append(1) or real_context(*a, **k)
try:
    people = [garmin_client(port) for _ in range(12)]
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(lambda c: c.client._run_request("GET", "x/y").json(), people * 5))
finally:
    urllib3_connection.create_urllib3_context = real_context
check("60 requests from 12 clients all answer", answers == [{"ok": True}] * 60, str(answers[:2]))
check("none of their connections loads the certificates again", not own_contexts, str(len(own_contexts)))
check("each client keeps its own connections", len({id(c.client._api_session) for c in people}) == 12)
for c in people:
    session_mod.close_client(c)
del people, c

print("\nsessions let go of their Garmin clients")


class Http:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class Inner:
    def __init__(self):
        self._api_session, self.cs = Http(), Http()

    def dumps(self):
        return "blob"


class FakeClient:
    def __init__(self):
        self.client = Inner()

    def login(self, tokenstore=None):
        return None, None

    def get_user_profile(self):
        return {"ok": True}


made: list[FakeClient] = []


def build(**_):
    c = FakeClient()
    made.append(c)
    session_mod._LIVE_CLIENTS.add(c)
    return c


session_mod.build_client = build
store.save_user("a***@example.com", "blob", "tok-a" * 4, email_hash="fp-a")
hosted._SESSIONS.clear()
hosted._SESSION_USED.clear()
gs = hosted.session_for("tok-a" * 4)
gs.run(lambda c: c.get_user_profile())
check("a live client is counted", session_mod.live_clients() >= 1)
hosted._SESSION_USED["tok-a" * 4] = time.monotonic() - hosted.SESSION_IDLE_S - 1
hosted.sweep_sessions()
client = made[-1]
check("the idle sweep closes its connections and its sign-in session",
      client.client._api_session.closed and client.client.cs.closed)
del gs, client, made[:]
gc.collect()
check("and the client is gone from memory once nothing holds it", session_mod.live_clients() == 0,
      str(session_mod.live_clients()))

saved_max = hosted.SESSIONS_MAX
hosted.SESSIONS_MAX = 3
for i in range(5):
    hosted.session_for(f"tok-{i}" * 4)
    time.sleep(0.001)
check("past the ceiling, the session used longest ago goes",
      len(hosted._SESSIONS) == 3 and f"tok-0" * 4 not in hosted._SESSIONS and f"tok-4" * 4 in hosted._SESSIONS,
      str(len(hosted._SESSIONS)))
hosted.SESSIONS_MAX = saved_max

gs2 = session_mod.GarminSession(tokenstore="blob", owner="x")
gs2._client = FakeClient()
for i in range(session_mod.MEMO_LIMIT + 50):
    gs2.remember(("k", i), i)
check("remembered answers stop at the limit, oldest first, not all at once",
      len(gs2._memo) == session_mod.MEMO_LIMIT and ("k", 0) not in gs2._memo
      and ("k", session_mod.MEMO_LIMIT + 49) in gs2._memo, str(len(gs2._memo)))

print("\nthe memory email")
w = memwatch.Watch(warn_mb=1200, warn_every=7200, guard_mb=1400)
check("below the line: nothing", not w.should_warn(900, 0))
check("one reading at the line: not yet (could be a blip)", not w.should_warn(1210, 40))
check("two heartbeats in a row at the line: an email", w.should_warn(1210, 100))
check("still high an hour later: nothing yet", not w.should_warn(1300, 3700))
check("still high two hours later: another", w.should_warn(1300, 7300))
check("back down, then up for two readings: at once (a new episode)",
      not w.should_warn(800, 7400) and not w.should_warn(1250, 7460) and w.should_warn(1250, 7520))

print("\nthe latency email")
lw = memwatch.LatencyWatch(limit_ms=15000, min_calls=30, every=7200, min_people=3)
for i in range(40):
    lw.note(2000, now=1000 + i)
check("a normal hour: nothing", lw.should_warn(1100)[0] is False)
for i in range(10):
    lw.note(40000, now=1200 + i, who=f"person{i % 3}")
fired, p95, n = lw.should_warn(1300)
check("p95 over 15 s across the hour, three people slow: an email", fired and p95 == 40000 and n == 50
      and lw.slow_people == 3, f"{fired} {p95} {n} {lw.slow_people}")
check("not again within 2 hours", lw.should_warn(1360)[0] is False)
check("calls older than an hour fall out", lw.p95(1000 + 3600 + 300)[1] == 0)
lw2 = memwatch.LatencyWatch(limit_ms=15000, min_calls=30)
for i in range(5):
    lw2.note(60000, now=1000 + i)
check("too few calls to say (one slow chat at night): nothing", lw2.should_warn(1100)[0] is False)
# Nov 27: one ChatGPT chat read 248 runs in 27 minutes, queued behind its own
# two Garmin slots, and took the hour's p95 to 16 s while everyone else's
# calls took 2-3 s. One account alone doesn't send the email.
lw3 = memwatch.LatencyWatch(limit_ms=15000, min_calls=30, min_people=3)
for i in range(60):
    lw3.note(2500, now=1000 + i, who=f"other{i % 20}")
for i in range(40):
    lw3.note(18000, now=1100 + i, who="busy-chat")
fired, p95, _ = lw3.should_warn(1200)
check("one account's long run of slow calls: no email, though the p95 is over 15 s",
      not fired and p95 > 15000 and lw3.slow_people == 1 and round(lw3.busiest_share, 1) == 0.4,
      f"{fired} {p95} {lw3.slow_people} {lw3.busiest_share}")
lw3.note(19000, now=1150, who="other1")
check("two people slow: still none", lw3.should_warn(1201)[0] is False and lw3.slow_people == 2)
lw3.note(21000, now=1160, who="other2")
check("a third person slow too: the email (Garmin is the likelier cause)", lw3.should_warn(1202)[0] is True
      and lw3.slow_people == 3)
check("the guard is at 1,400", not w.should_restart(1399) and w.should_restart(1400))

# Dec 13: the web process stays under a 1,200 MB ceiling: the email at 1,000, the restart at 1,150.
if "GARMIN_MCP_MEMORY_WARN_MB" not in os.environ and "GARMIN_MCP_MEMORY_GUARD_MB" not in os.environ:
    check("the defaults: the email at 1,000 MB, the guard at 1,150 MB",
          memwatch.WARN_MB == 1000 and memwatch.GUARD_MB == 1150, f"{memwatch.WARN_MB} {memwatch.GUARD_MB}")
    check("the server reads the same numbers", hosted.MEMORY_WARN_MB == 1000 and hosted.MEMORY_GUARD_MB == 1150)
    d = memwatch.Watch()
    check("a default watch restarts at 1,150, not below", not d.should_restart(1149) and d.should_restart(1150))
    check("both under the 1,200 MB ceiling, the email first", memwatch.WARN_MB < memwatch.GUARD_MB < 1200)

# Dec 13: at night a ten-minute Garmin blip tripped the alert and it came back every ~40 minutes,
# because the p95 dipping under the line reset the 2-hour wait. An episode now ends only after
# 30 minutes in a row under the line; the line is 25 s and it takes 5 people.
check("the defaults: a 25 s line, 5 people, 30 minutes to clear",
      (memwatch.LATENCY_P95_MS == 25000 or "GARMIN_MCP_LATENCY_ALERT_MS" in os.environ)
      and (memwatch.LATENCY_MIN_PEOPLE == 5 or "GARMIN_MCP_LATENCY_ALERT_PEOPLE" in os.environ)
      and memwatch.LATENCY_CLEAR_S == 1800)
ld = memwatch.LatencyWatch()
check("a new watch takes them", ld.limit_ms == memwatch.LATENCY_P95_MS and ld.min_people == memwatch.LATENCY_MIN_PEOPLE
      and ld.clear_after == 1800)


def lat_watch() -> memwatch.LatencyWatch:
    return memwatch.LatencyWatch(limit_ms=25000, window=600, min_calls=30, every=7200, min_people=5,
                                 clear_after=1800, timeout_ms=30000)


def calm(lw_: memwatch.LatencyWatch, start: float, end: float) -> None:
    for t in range(int(start), int(end), 10):
        lw_.note(2000, now=t, who=f"p{t % 7}")


def blip(lw_: memwatch.LatencyWatch, at: float) -> None:
    calm(lw_, at - 400, at)
    for i in range(10):
        lw_.note(40000, now=at - 10 + i, who=f"slow{i % 5}")


t0 = 10000
lh = lat_watch()
blip(lh, t0)
check("a Garmin blip across five people: an email", lh.should_warn(t0)[0] is True and lh.slow_people == 5)
calm(lh, t0 + 100, t0 + 700)
check("a dip under the line 12 minutes later: nothing", lh.should_warn(t0 + 700)[0] is False)
check("and the episode is still open (warned_at kept)", lh.warned_at == t0)
blip(lh, t0 + 1300)
check("slow again after a 10 minute dip: no new email within the 2 hours",
      lh.should_warn(t0 + 1300)[0] is False and lh.warned_at == t0)
calm(lh, t0 + 1400, t0 + 1900)
check("another dip: still nothing", lh.should_warn(t0 + 1900)[0] is False)
blip(lh, t0 + 7250)
check("still slow 2 hours on: the repeat", lh.should_warn(t0 + 7250)[0] is True)

lc = lat_watch()
blip(lc, t0)
check("a second watch: first email", lc.should_warn(t0)[0] is True)
calm(lc, t0 + 100, t0 + 700)
check("under the line: the clock starts", lc.should_warn(t0 + 700)[0] is False and lc.warned_at == t0)
calm(lc, t0 + 700, t0 + 2500)
check("29 minutes under the line: the episode is still open", lc.should_warn(t0 + 2499)[0] is False and lc.warned_at == t0)
check("30 minutes under the line: the episode ends", lc.should_warn(t0 + 2500)[0] is False and lc.warned_at is None)
blip(lc, t0 + 2700)
check("slow after that: a new email, well inside the old 2 hours", lc.should_warn(t0 + 2700)[0] is True)

lt = lat_watch()
calm(lt, t0 - 400, t0)
for i in range(3):
    lt.note(30000, now=t0 - 20 + i, who=f"p{i}")
lt.note(29999, now=t0 - 10, who="p9")
lt.note_timeouts(2, now=t0 - 15)
lt.note_timeouts(5, now=t0 - 5)   # the running count: 3 new
check("calls at the timeout, and Garmin timeouts, in the last hour", lt.timeout_counts(t0) == (3, 5), str(lt.timeout_counts(t0)))
lt.note_timeouts(1, now=t0)       # the count restarted (a heartbeat): 1 new
check("a restarted count adds what's new", lt.timeout_counts(t0)[1] == 6, str(lt.timeout_counts(t0)))
check("they fall out with the hour", lt.timeout_counts(t0 + 700) == (0, 0), str(lt.timeout_counts(t0 + 700)))

print("\nthe profile: off unless GARMIN_MCP_MEMORY_PROFILE=1 (Dec 14)")
os.environ.pop("GARMIN_MCP_MEMORY_PROFILE", None)
touched: list[str] = []
real_start, real_take, real_compare = tracemalloc.start, tracemalloc.take_snapshot, tracemalloc.Snapshot.compare_to
tracemalloc.start = lambda *a, **k: touched.append("start")
tracemalloc.take_snapshot = lambda *a, **k: touched.append("take_snapshot")
tracemalloc.Snapshot.compare_to = lambda *a, **k: touched.append("compare_to") or []
try:
    off = memwatch.Watch(profile_mb=600, profile_every=1800)
    seen = [off.profile(rss, at) for rss, at in ((700, 0), (720, 10), (900, 1900), (1100, 4000))]
finally:
    tracemalloc.start, tracemalloc.take_snapshot, tracemalloc.Snapshot.compare_to = real_start, real_take, real_compare
check("off by default: never a profile, however high memory goes", not off.profile_on and seen == [None] * 4, str(seen))
check("off by default: tracemalloc never started, snapshotted or compared",
      touched == [] and not tracemalloc.is_tracing(), str(touched))
for value, on in (("1", True), ("0", False), ("", False), ("yes", False)):
    os.environ["GARMIN_MCP_MEMORY_PROFILE"] = value
    check(f"GARMIN_MCP_MEMORY_PROFILE={value!r}: {'on' if on else 'off'}", memwatch.Watch().profile_on is on)
os.environ.pop("GARMIN_MCP_MEMORY_PROFILE", None)

print("\nthe profile, switched on")
os.environ["GARMIN_MCP_MEMORY_PROFILE"] = "1"
p = memwatch.Watch(profile_mb=600, profile_every=1800)
os.environ.pop("GARMIN_MCP_MEMORY_PROFILE", None)
was_tracing = tracemalloc.is_tracing()
check("below 600 MB: off", p.profile(400, 0) is None and not tracemalloc.is_tracing())
check("above it: tracing starts, first look taken", p.profile(700, 10) is None and tracemalloc.is_tracing())
hoard = [bytearray(1024) for _ in range(3000)]  # about 3 MB that stays
check("between looks: nothing", p.profile(700, 900) is None)
top = p.profile(720, 1820)
check("30 minutes on: the 20 places that grew most, with file and line",
      bool(top) and len(top) <= 20 and any("memory_test.py" in line for line in top), str((top or [])[:2]))
p.profile(300, 2000)
check("well back down: tracing stops again", not tracemalloc.is_tracing())
del hoard

print("\nthe heartbeat doesn't wait for a running profile")
import threading  # noqa: E402

release, entered = threading.Event(), threading.Event()
profile_calls: list[float] = []


class SlowProfile(memwatch.Watch):
    def profile(self, rss_mb, now=None):
        profile_calls.append(rss_mb)
        entered.set()
        release.wait(30)  # a snapshot and compare that takes minutes
        return None


real_watch, real_enabled, real_beat = hosted._WATCH, analytics.enabled, hosted.heartbeat_once
beats: list[dict] = []
hosted._WATCH = SlowProfile(warn_mb=10**6, guard_mb=10**6, profile_mb=600, profile_on=True)
analytics.enabled = lambda: True
hosted.heartbeat_once = lambda figures: beats.append(dict(figures)) or {"rss_mb": figures.get("rss_mb")}
try:
    started = time.monotonic()
    first = hosted.vitals_once(now=500, figures={"rss_mb": 700})
    entered.wait(5)
    second = hosted.vitals_once(now=560, figures={"rss_mb": 710})
    took = time.monotonic() - started
    check("the profile runs in its own thread", entered.is_set() and any(
        t.name == "memory-profile" for t in threading.enumerate()))
    check("two heartbeats sent while the profile is still running",
          len(beats) == 2 and first.get("rss_mb") == 700 and second.get("rss_mb") == 710 and took < 5,
          f"{len(beats)} beats in {took:.1f} s")
    check("a minute with a profile running doesn't start another", profile_calls == [700], str(profile_calls))
finally:
    release.set()
    for t in threading.enumerate():
        if t.name == "memory-profile":
            t.join(5)
    hosted._WATCH, analytics.enabled, hosted.heartbeat_once = real_watch, real_enabled, real_beat
hosted.vitals_once(now=620, figures={"rss_mb": 300})
check("off: vitals starts no profile thread",
      not hosted._WATCH.profile_on and not any(t.name == "memory-profile" for t in threading.enumerate()))

print("\nthe minute's check in the server")
emails.clear()
sent.clear()
hosted._WATCH = memwatch.Watch(warn_mb=1200, warn_every=7200, guard_mb=1400, profile_mb=10**6)
analytics.enabled = lambda: True
hosted.vitals_once(now=940, figures={"rss_mb": 1250, "machine_available_mb": 500, "machine_total_mb": 1971})
beat = hosted.vitals_once(now=1000, figures={"rss_mb": 1250, "machine_available_mb": 500, "machine_total_mb": 1971})
check("high memory emails, and says it repeats every 2 hours",
      len(emails) == 1 and "every 2 hours" in emails[0][1] and "1250 MB" in emails[0][0], str(emails[:1]))
check("the heartbeat carries free memory, live Garmin clients and the cache's size",
      beat.get("free_mb") == 500 and "garmin_clients_live" in beat and "cache_entries" in beat, str(beat))
hosted.vitals_once(now=1060, figures={"rss_mb": 1260})
check("a minute later: no second email", len(emails) == 1)

emails.clear()
from garmin_mcp import telemetry  # noqa: E402
hosted._LATENCY = memwatch.LatencyWatch(limit_ms=25000, min_calls=30, min_people=5, timeout_ms=30000)
for i in range(40):
    hosted._LATENCY.note(2000, now=20000 + i, who=f"p{i % 9}")
for i in range(10):
    hosted._LATENCY.note(31000, now=20050 + i, who=f"slow{i % 5}")
telemetry.count("garmin_timeouts", 7)
hosted.vitals_once(now=20100, figures={"rss_mb": 300})
slow_mail = [e for e in emails if "is slow" in e[0]]
check("the slow email says how many calls hit the timeout and how many were Garmin timeouts",
      len(slow_mail) == 1 and "10 calls took 30 s or longer" in slow_mail[0][1] and "7 were Garmin timeouts" in slow_mail[0][1],
      str(slow_mail))
telemetry.take()
emails.clear()

killed: list[int] = []
real_kill, real_timer = os.kill, hosted.threading.Timer
hosted.os.kill = lambda pid, sig: killed.append(sig)


class NoTimer:
    def __init__(self, *a, **k):
        pass

    def start(self):
        pass


hosted.threading.Timer = NoTimer
try:
    hosted.vitals_once(now=1120, figures={"rss_mb": 1450})
finally:
    hosted.os.kill, hosted.threading.Timer = real_kill, real_timer
import signal  # noqa: E402

check("past 1,400 MB: a graceful stop is asked for (SIGTERM to itself)", killed == [signal.SIGTERM], str(killed))
check("with an email saying it restarted itself", any("restarted itself" in s for s, _ in emails))
check("recorded so the next start says memory_guard", store.get_setting(hosted.LAST_EXIT) == "memory_guard")
check("the next start's server_started says memory_guard", hosted.note_start()["reason"] == "memory_guard")
check("a watchdog restart still says so", hosted.start_reason("watchdog", "a", "a") == "watchdog restart")
hosted._GUARD_TRIPPED.clear()

print("\nthe worker's ceiling")
from garmin_mcp import worker  # noqa: E402

check("below 700 MB: carries on", not worker.guard_check(500) and not worker._stop.is_set())
check("past it: stops taking jobs so supervise.py starts a fresh one",
      worker.guard_check(720) and worker._stop.is_set())

print("\ntool errors in the heartbeat")
from garmin_mcp import telemetry  # noqa: E402

telemetry.take()
check("a conflict isn't an error", hosted.error_category("That workout is already on the calendar") == "conflict")

print("\nthe disk check in the server")
emails.clear()
hosted._DISK = memwatch.DiskWatch(warn_pct=70, warn_every=12 * 3600)
real_disk = memwatch.disk_figures
memwatch.disk_figures = lambda path: {"disk_used_pct": 82.0, "disk_free_mb": 180, "disk_total_mb": 1000}
beat = hosted.vitals_once(now=5000, figures={"rss_mb": 300})
hosted.vitals_once(now=5060, figures={"rss_mb": 300})
check("a volume past 70% emails once, saying what to do", len(emails) == 1 and "82% full" in emails[0][0]
      and "fly volumes extend" in emails[0][1] and "12 hours" in emails[0][1], str(emails))
check("the heartbeat carries how full it is", beat.get("disk_used_pct") == 82.0 and beat.get("disk_free_mb") == 180, str(beat))
memwatch.disk_figures = real_disk

print("\nthe database write check")
emails.clear()
hosted._WRITES = memwatch.WriteWatch(warn_every=7200)
real_probe = hosted.store.write_probe
hosted.store.write_probe = lambda: False
beat1 = hosted.vitals_once(now=9000, figures={"rss_mb": 300})
check("one failed write: no email yet", not any("cannot write" in e[0] for e in emails))
beat2 = hosted.vitals_once(now=9060, figures={"rss_mb": 300})
hosted.vitals_once(now=9120, figures={"rss_mb": 300})
check("two in a row: one email, not repeated each minute",
      sum("cannot write" in e[0] for e in emails) == 1 and "fly volumes extend" in [e for e in emails if "cannot write" in e[0]][0][1], str(emails))
check("the heartbeat says the write failed", beat2.get("db_write_ok") is False, str(beat2))
hosted.store.write_probe = real_probe
beat3 = hosted.vitals_once(now=9180, figures={"rss_mb": 300})
check("and ok again once it can", beat3.get("db_write_ok") is True)
w = memwatch.WriteWatch(warn_every=7200)
check("a failure after a success starts counting again; 2 hours between emails",
      [w.should_warn(ok, t) for ok, t in [(False, 0), (True, 60), (False, 120), (False, 180), (False, 240), (False, 7381)]]
      == [False, False, False, True, False, True])
from starlette.testclient import TestClient  # noqa: E402
client_deep = TestClient(hosted.mcp.streamable_http_app())
r_ok = client_deep.get("/health/deep")
hosted.store.write_probe = lambda: False
r_bad = client_deep.get("/health/deep")
hosted.store.write_probe = real_probe
check("/health/deep?fail=1 answers 503 as a failed write would, whatever the database says",
      client_deep.get("/health/deep?fail=1").status_code == 503 and client_deep.get("/health/deep").status_code == 200)
check("/health/deep is 200 when the database takes a write and 503 when it can't; /health stays ok",
      r_ok.status_code == 200 and r_bad.status_code == 503 and client_deep.get("/health").status_code == 200,
      f"{r_ok.status_code} {r_bad.status_code}")

print("\nheartbeat pings to the outside monitor")
from garmin_mcp import uptime, worker  # noqa: E402
sent_urls: list[str] = []
real_urlopen = uptime.urllib.request.urlopen


class _Ok:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


uptime.urllib.request.urlopen = lambda req, timeout=None: sent_urls.append(req.full_url) or _Ok()
for k in uptime.ENV.values():
    os.environ.pop(k, None)
check("no URL set: nothing is sent", uptime.ping("web", wait=True) is False and not sent_urls)
os.environ[uptime.ENV["web"]] = "https://uptime.example/api/v1/heartbeat/secret-token"
check("a URL set: one ping, to that URL", uptime.ping("web", wait=True) is True and sent_urls == [os.environ[uptime.ENV["web"]]])
os.environ[uptime.ENV["worker"]] = "http://insecure.example/x"
check("a URL that isn't https is ignored", uptime.ping("worker", wait=True) is False)
sent_urls.clear()
hosted._WRITES = memwatch.WriteWatch(warn_every=7200)
hosted.store.write_probe = lambda: True
hosted.vitals_once(now=20000, figures={"rss_mb": 300})
import threading as _t  # noqa: E402
for th in [t for t in _t.enumerate() if t.name == "uptime-ping"]:
    th.join(2)
check("the web process pings when its write check passes", len(sent_urls) == 1, str(sent_urls))
sent_urls.clear()
hosted.store.write_probe = lambda: False
hosted.vitals_once(now=20060, figures={"rss_mb": 300})
for th in [t for t in _t.enumerate() if t.name == "uptime-ping"]:
    th.join(2)
check("and says nothing when the write fails: silence is the alarm", not sent_urls, str(sent_urls))
hosted.store.write_probe = real_probe
uptime.urllib.request.urlopen = lambda req, timeout=None: (_ for _ in ()).throw(OSError("down"))
check("a ping that fails is dropped without a word of the URL", uptime.ping("web", wait=True) is True)
uptime.urllib.request.urlopen = real_urlopen
for k in uptime.ENV.values():
    os.environ.pop(k, None)
check("the worker's pings stop when its dispatcher hasn't got through a pass for 90 seconds",
      time.time() - worker._last_dispatch_ok[0] >= worker.DISPATCH_STALE_S)

print()
if failures:
    print(f"{len(failures)} check(s) failed: {', '.join(failures)}")
    raise SystemExit(1)
print("all checks passed")
