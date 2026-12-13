"""Is the off-site backup (Litestream) running, and how far behind is it? (Dec 13)

Until Dec 13 Litestream was in the image but never ran: no bucket was set, so
the only copies of the database were Fly's own volume snapshots, in the same
provider as the volume. Nothing said so. This makes it loud:

- every heartbeat and server_health carries `backup` ("off", "ok" or "behind")
  and `backup_lag_s`: seconds since Litestream last wrote a change to the
  bucket, null while backup is off;
- the server's log says BACKUP OFF at start while no bucket is set;
- an email to support (support_mail.send_alert) once two heartbeats in a row
  find backup off, or more than LAG_WARN_S behind. While it's off (no bucket
  set: a known state until one is made) it repeats at most once a day
  (OFF_ALERT_EVERY_S); once a bucket is set and it falls behind, every
  ALERT_EVERY_S (6 h). When each last went is kept in the database, so a
  restart loop doesn't send one each start.

How the lag is read: scripts/start.sh runs the server as Litestream's child,
and litestream.yml has Litestream serve its metrics on 127.0.0.1 only. Each
time it writes a WAL segment to the bucket its replica counters
(litestream_replica_wal_bytes, _wal_index, _wal_offset) move. The server
writes one small row every minute (store.write_probe), so a healthy replica
moves at least once a minute; the lag is the time since they last moved, to
the heartbeat's minute. No bucket name, endpoint or key is read here or sent
anywhere: only whether one is set.
"""

from __future__ import annotations

import logging
import os
import time
import urllib.request
from typing import Callable, Mapping

log = logging.getLogger(__name__)

METRICS_URL = os.environ.get("LITESTREAM_METRICS_URL", "http://127.0.0.1:9090/metrics")
LAG_WARN_S = 15 * 60
ALERT_EVERY_S = 6 * 3600  # "behind": a bucket is set and copying stopped
OFF_ALERT_EVERY_S = 24 * 3600  # "off": no bucket set
ALERT_NOTE = "backup_alert_at"  # settings row: when the last "behind" email went
OFF_ALERT_NOTE = "backup_off_alert_at"  # and the last "off" one


def enabled(env: Mapping[str, str] | None = None) -> bool:
    """Whether start.sh runs the server under Litestream: the same test it makes."""
    env = os.environ if env is None else env
    if env.get("LITESTREAM_BUCKET", "").strip():
        return True
    return bool(env.get("BUCKET_NAME", "").strip() and env.get("AWS_ENDPOINT_URL_S3", "").strip())


def read_metrics(url: str = METRICS_URL, timeout: float = 3.0) -> str | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 - fixed local address
            return response.read(1_000_000).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001 - not answering is what we measure
        return None


def replica_progress(text: str | None) -> tuple[float, ...] | None:
    """The replica counters, in a fixed order; None when there are none (not replicating yet)."""
    if not text:
        return None
    found: list[tuple[str, float]] = []
    for line in text.splitlines():
        if line.startswith("litestream_replica_wal_"):
            name, _, value = line.rpartition(" ")
            try:
                found.append((name, float(value)))
            except ValueError:
                continue
    return tuple(v for _, v in sorted(found)) or None


def alert(at: float, status: Mapping[str, object]) -> tuple[str, str]:
    """The email: subject and text, naming no bucket and no key."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    when = datetime.fromtimestamp(at, ZoneInfo("Europe/London")).strftime("%a %d %b %H:%M")
    if status.get("backup") == "off":
        return (f"Daash backup is OFF ({when})",
                f"At {when} (UK time) the server was running with no off-site backup: no Litestream bucket is "
                "set, so the only copies of the database are Fly's volume snapshots, in the same provider as "
                "the volume, up to a day old. Switch it on with the commands in docs/RECOVERY.md "
                "(`fly storage create`), then run the Restore drill workflow. This repeats once a day "
                "while backup stays off.\n")
    lag = int(status.get("backup_lag_s") or 0)
    return (f"Daash backup is {lag // 60} minutes behind ({when})",
            f"At {when} (UK time) Litestream had written nothing to the backup bucket for {lag // 60} minutes "
            f"(the line is {LAG_WARN_S // 60}). The server writes every minute, so a working backup moves at "
            "least that often. Look at the server's log for litestream lines (bucket keys revoked or "
            "expired, the bucket gone, storage down) and run the Restore drill workflow to see how old the "
            "newest copy is. This repeats every 6 hours while it stays behind.\n")


class BackupWatch:
    """One step per heartbeat: the backup fields, and whether to email."""

    def __init__(self, env: Mapping[str, str] | None = None,
                 read: Callable[[], str | None] = read_metrics,
                 clock: Callable[[], float] = time.time,
                 lag_warn_s: float = LAG_WARN_S, alert_every_s: float = ALERT_EVERY_S,
                 off_alert_every_s: float = OFF_ALERT_EVERY_S) -> None:
        self.env, self.read, self.clock = env, read, clock
        self.lag_warn_s, self.alert_every_s, self.off_alert_every_s = lag_warn_s, alert_every_s, off_alert_every_s
        self.started = clock()
        self.last_progress: tuple[float, ...] | None = None
        self.last_moved_at: float | None = None
        self.bad_in_a_row = 0
        self.said_off = False
        self.last: dict[str, object] = {"backup": "off" if not enabled(env) else "ok", "backup_lag_s": None}

    def status(self, now: float | None = None) -> dict[str, object]:
        now = self.clock() if now is None else now
        if not enabled(self.env):
            if not self.said_off:
                self.said_off = True
                log.warning("BACKUP OFF: no Litestream bucket is set, so nothing is copied off Fly. "
                            "See docs/RECOVERY.md.")
            self.last = {"backup": "off", "backup_lag_s": None}
            return self.last
        progress = replica_progress(self.read())
        if progress is not None and progress != self.last_progress:
            self.last_progress, self.last_moved_at = progress, now
        # Never moved since this process started: count from the start.
        since = self.last_moved_at if self.last_moved_at is not None else self.started
        lag = max(0, round(now - since))
        self.last = {"backup": "behind" if lag > self.lag_warn_s else "ok", "backup_lag_s": lag}
        return self.last

    def step(self, now: float | None = None, get_note: Callable[[str], str] | None = None,
             set_note: Callable[[str, str], None] | None = None) -> tuple[dict[str, object], bool]:
        """(the fields, whether to send the email now). Two bad heartbeats in a row, then no
        more often than once a day while off, or every alert_every_s while behind, counted
        from the time kept in the database for that state."""
        now = self.clock() if now is None else now
        status = self.status(now)
        if status["backup"] == "ok":
            self.bad_in_a_row = 0
            return status, False
        self.bad_in_a_row += 1
        if self.bad_in_a_row < 2:
            return status, False
        off = status["backup"] == "off"
        note, every = (OFF_ALERT_NOTE, self.off_alert_every_s) if off else (ALERT_NOTE, self.alert_every_s)
        last_sent = 0.0
        if get_note is not None:
            try:
                last_sent = float(get_note(note) or 0)
            except (ValueError, TypeError):
                last_sent = 0.0
        if now - last_sent < every:
            return status, False
        if set_note is not None:
            set_note(note, str(int(now)))
        return status, True


WATCH = BackupWatch()
