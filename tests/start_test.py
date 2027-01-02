"""How the hosted server starts: under Litestream only when backup is set up.

Runs scripts/start.sh with stand-in `litestream` and `python` commands that
record how they were called, so nothing real starts.

    python tests/start_test.py
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
START = ROOT / "scripts" / "start.sh"

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{f' — {detail}' if detail else ''}")
    if not ok:
        failures.append(name)


def run(env_extra: dict[str, str], stderr: list[str] | None = None, restore: str = "ok",
        exit_codes: list[int] | None = None) -> list[str]:
    """restore: "ok"; "fail" (the bucket can't be read, nothing written);
    "fail2" (fails twice, then works); or "partial" (fails after writing part
    of the database file)."""
    with tempfile.TemporaryDirectory() as tmp:
        bin_dir = Path(tmp) / "bin"
        bin_dir.mkdir()
        log = Path(tmp) / "calls"
        for name in ("litestream", "python"):
            stub = bin_dir / name
            body = f'#!/bin/sh\necho "{name} $*" >> "{log}"\n'
            if name == "litestream" and restore != "ok":
                body += 'if [ "$1" = restore ]; then\n'
                if restore == "fail2":
                    count = Path(tmp) / "restores"
                    body += f'  echo x >> "{count}"; [ "$(wc -l < "{count}")" -gt 2 ] && exit 0\n'
                if restore == "partial":
                    body += '  for last; do :; done; echo half > "$last"\n'
                body += '  echo "cannot read bucket" >&2; exit 1\nfi\n'
            stub.write_text(body)
            stub.chmod(0o755)
        env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "LITESTREAM_CONFIG": "/cfg.yml", "RESTORE_RETRY_S": "0",
               **env_extra}
        if "GARMIN_MCP_DB" in env and env["GARMIN_MCP_DB"].startswith("TMP/"):
            env["GARMIN_MCP_DB"] = str(Path(tmp) / env["GARMIN_MCP_DB"][4:])
        done = subprocess.run(["sh", str(START)], env=env, check=exit_codes is None, timeout=20,
                              capture_output=True, text=True)
        if exit_codes is not None:
            exit_codes.append(done.returncode)
        if stderr is not None:
            stderr.append(done.stderr)
        if "GARMIN_MCP_DB" in env and stderr is not None:
            stderr.append("db file exists" if Path(env["GARMIN_MCP_DB"]).exists() else "no db file")
        return log.read_text().splitlines() if log.exists() else []

print("without backup set up")
err: list[str] = []
calls = run({}, err)
check("the server (web and worker, under the supervisor) starts, and Litestream is never called",
      calls == ["python -m garmin_mcp.supervise"], str(calls))
check("and says BACKUP OFF loudly in the log", "BACKUP OFF" in err[0], err[0])
err = []
run({"LITESTREAM_BUCKET": "daash-backup"}, err)
check("with a bucket set it doesn't", "BACKUP OFF" not in err[0], err[0])

print("\nwith a bucket set")
calls = run({"LITESTREAM_BUCKET": "daash-backup", "GARMIN_MCP_DB": "/data/db.sqlite3"})
check("first it restores, but only onto an empty volume and only from a replica that exists",
      len(calls) == 2 and calls[0] == "litestream restore -config /cfg.yml -if-db-not-exists -if-replica-exists /data/db.sqlite3",
      str(calls))
check("then it replicates, with the server as its child",
      len(calls) == 2 and calls[1] == "litestream replicate -config /cfg.yml -exec python -m garmin_mcp.supervise", str(calls))

print("\nwith a bucket set, but it can't be read and the volume is empty")
err, codes = [], []
calls = run({"LITESTREAM_BUCKET": "daash-backup", "GARMIN_MCP_DB": "TMP/db.sqlite3", "RESTORE_MAX_TRIES": "3"},
            err, restore="fail", exit_codes=codes)
check("it keeps retrying the restore (3 tries here; on the server, for ever)",
      [c.split()[1] for c in calls] == ["restore"] * 3, str(calls))
check("and never starts the server, so no empty database is made",
      not any(c.startswith(("python", "litestream replicate")) for c in calls) and err[1] == "no db file",
      f"{calls} {err[1:]}")
check("the log says RESTORE FAILED, that the server isn't running, and what recovers it",
      err[0].count("RESTORE FAILED (try") == 3 and "NOT running" in err[0] and "by itself once the bucket answers" in err[0]
      and "fly secrets set" in err[0], err[0][:400])
err, codes = [], []
calls = run({"LITESTREAM_BUCKET": "daash-backup", "GARMIN_MCP_DB": "TMP/db.sqlite3"}, err, restore="fail2", exit_codes=codes)
check("once the bucket answers, it restores and starts under Litestream by itself",
      codes == [0] and [c.split()[1] for c in calls] == ["restore", "restore", "restore", "replicate"]
      and calls[-1] == "litestream replicate -config /cfg.yml -exec python -m garmin_mcp.supervise", str(calls))
err, codes = [], []
calls = run({"LITESTREAM_BUCKET": "daash-backup", "GARMIN_MCP_DB": "TMP/db.sqlite3"}, err, restore="partial", exit_codes=codes)
check("a failed restore that left a file behind: refuses to start on it, without retrying",
      codes == [1] and calls == [c for c in calls if c.startswith("litestream restore")] and len(calls) == 1, f"{codes} {calls}")
check("and says why", "possibly partial" in err[0], err[0])

print("\na Tigris bucket from `fly storage create`")
calls = run({"BUCKET_NAME": "daash-backup", "AWS_ENDPOINT_URL_S3": "https://fly.storage.tigris.dev",
             "AWS_ACCESS_KEY_ID": "id", "AWS_SECRET_ACCESS_KEY": "secret", "GARMIN_MCP_DB": "/data/db.sqlite3"})
check("its secrets switch Litestream on with no LITESTREAM_* set",
      len(calls) == 2 and calls[1].startswith("litestream replicate"), str(calls))
calls = run({"BUCKET_NAME": "something-else"})
check("a BUCKET_NAME alone, with no storage endpoint, doesn't",
      calls == ["python -m garmin_mcp.supervise"], str(calls))

print("\nthe way back to one process")
calls = run({"GARMIN_MCP_WORKER": "inline"})
check("GARMIN_MCP_WORKER=inline runs the web process alone, background jobs on its threads",
      calls == ["python -m garmin_mcp.hosted"], str(calls))

print("\nthe database path")
calls = run({"LITESTREAM_BUCKET": "daash-backup"})
check("defaults to the volume's database when none is set",
      calls[:1] == ["litestream restore -config /cfg.yml -if-db-not-exists -if-replica-exists /data/garmin-mcp.sqlite3"],
      str(calls))

print("\nthe config")
text = (ROOT / "litestream.yml").read_text()
check("names no bucket, endpoint or key itself: they come from Fly secrets",
      all(f"${{{v}}}" in text for v in ("LITESTREAM_BUCKET", "LITESTREAM_ENDPOINT", "LITESTREAM_ACCESS_KEY_ID",
                                        "LITESTREAM_SECRET_ACCESS_KEY", "GARMIN_MCP_DB")))
docker = (ROOT / "Dockerfile").read_text()
check("the image starts through this script", 'CMD ["sh", "/app/scripts/start.sh"]' in docker)
check("and pins Litestream to a checksum", "LITESTREAM_SHA256=" in docker and "sha256sum -c" in docker)


# ---------------------------------------------------------------- the server's side
# backup / backup_lag_s on the heartbeat, the email, and no secret anywhere.
import io  # noqa: E402
import logging  # noqa: E402
import sys  # noqa: E402

sys.path.insert(0, str(ROOT))
_tmp = tempfile.mkdtemp()
for _name in ("LITESTREAM_BUCKET", "BUCKET_NAME", "AWS_ENDPOINT_URL_S3"):
    os.environ.pop(_name, None)
os.environ["GARMIN_MCP_DB"] = str(Path(_tmp) / "start-test.sqlite3")
from cryptography.fernet import Fernet  # noqa: E402

os.environ.setdefault("GARMIN_MCP_SECRET", Fernet.generate_key().decode())
from garmin_mcp import store  # noqa: E402

store.DB_PATH = Path(os.environ["GARMIN_MCP_DB"])
from garmin_mcp import analytics, backupwatch, hosted, support_mail  # noqa: E402

captured: list[tuple[str, dict]] = []
alerts: list[tuple[str, str]] = []
analytics.enabled = lambda: True
analytics.capture = lambda event, subject=None, properties=None, **_: captured.append((event, dict(properties or {})))
support_mail.send_alert = lambda subject, text: alerts.append((subject, text)) or True
log_buffer = io.StringIO()
_handler = logging.StreamHandler(log_buffer)
logging.getLogger().addHandler(_handler)
logging.getLogger().setLevel(logging.INFO)

print("\nthe server with LITESTREAM_BUCKET unset")
hosted.backupwatch.WATCH = backupwatch.BackupWatch()
t0 = 1_800_000_000.0
beats = [hosted.vitals_once(now=t0 + 60 * i) for i in range(4)]
check("every heartbeat says backup off", all(b.get("backup") == "off" for b in beats), str([b.get("backup") for b in beats]))
check("and backup_lag_s is null", all("backup_lag_s" in b and b["backup_lag_s"] is None for b in beats))
check("the alert fires once over four heartbeats (on the second)", len(alerts) == 1, str([a[0] for a in alerts]))
check("its subject says backup is OFF", bool(alerts) and "backup is OFF" in alerts[0][0], alerts[0][0] if alerts else "")
check("the log says BACKUP OFF", "BACKUP OFF" in log_buffer.getvalue())
hosted.backupwatch.WATCH = backupwatch.BackupWatch()  # a restart: the day is kept in the database
for i in range(3):
    hosted.vitals_once(now=t0 + 3600 + 60 * i)
check("a restart an hour later doesn't send it again", len(alerts) == 1, str(len(alerts)))
for h in (6, 12, 23):
    hosted.vitals_once(now=t0 + h * 3600 + 120)
check("nor 6, 12 or 23 hours on: while off it's at most once a day", len(alerts) == 1, str(len(alerts)))
hosted.vitals_once(now=t0 + 24 * 3600 + 120)
check("a day on, it goes again", len(alerts) == 2, str(len(alerts)))
health = dict(backupwatch.WATCH.last)
check("server_health gets the same fields", health == {"backup": "off", "backup_lag_s": None}, str(health))

print("\nwith a bucket set: the lag")
metrics = {"text": None}
env_on = {"LITESTREAM_BUCKET": "drill-bucket-name-xyz"}
clock = {"t": t0}
watch = backupwatch.BackupWatch(env=env_on, read=lambda: metrics["text"], clock=lambda: clock["t"])
notes: dict[str, str] = {}
get, put = (lambda k: notes.get(k, "")), (lambda k, v: notes.__setitem__(k, v))
def at(minutes: float, wal_bytes: int | None) -> tuple[dict, bool]:
    clock["t"] = t0 + minutes * 60
    metrics["text"] = (None if wal_bytes is None else
                       f'# HELP x\nlitestream_replica_wal_bytes{{db="/data/x",name="s3"}} {wal_bytes}\n'
                       f'litestream_replica_wal_offset{{db="/data/x",name="s3"}} {wal_bytes}\n')
    return watch.step(get_note=get, set_note=put)
st, send = at(0, 100)
check("a replica that moved: backup ok, lag 0", st == {"backup": "ok", "backup_lag_s": 0} and not send, str(st))
st, send = at(1, 200)
check("moving every minute stays at 0", st["backup_lag_s"] == 0 and not send, str(st))
st, send = at(10, 200)
check("no move for 9 minutes: lag 540 s, still ok", st == {"backup": "ok", "backup_lag_s": 540} and not send, str(st))
st, send = at(17, 200)
check("past 15 minutes: behind, but one heartbeat isn't enough", st["backup"] == "behind" and not send, str(st))
st, send = at(18, None)
check("Litestream not answering counts as not moving; the second heartbeat sends it",
      st == {"backup": "behind", "backup_lag_s": 17 * 60} and send, str(st))
subject, text = backupwatch.alert(clock["t"], st)
check("its subject says how far behind", "17 minutes behind" in subject, subject)
st, send = at(19, None)
check("and not again the next minute", not send)
st, send = at(18 + 5 * 60, None)
check("nor 5 hours on", not send and st["backup"] == "behind")
st, send = at(18 + 6 * 60, None)
check("behind keeps the 6-hour repeat (not the daily one used while off)", send, str(st))
notes_before = dict(notes)
off_watch = backupwatch.BackupWatch(env={}, clock=lambda: clock["t"])
off_watch.step(get_note=get, set_note=put)
_, off_send = off_watch.step(get_note=get, set_note=put)
check("an 'off' email isn't held back by a recent 'behind' one: each state has its own clock",
      off_send and notes.get(backupwatch.OFF_ALERT_NOTE) and notes.get(backupwatch.ALERT_NOTE) == notes_before.get(backupwatch.ALERT_NOTE),
      str(notes))
st, send = at(20, 300)
check("moving again: back to ok", st == {"backup": "ok", "backup_lag_s": 0} and not send, str(st))
tigris = {"BUCKET_NAME": "b", "AWS_ENDPOINT_URL_S3": "https://e"}
check("a Tigris bucket counts as set, as in start.sh",
      backupwatch.enabled(tigris) and not backupwatch.enabled({"BUCKET_NAME": "b"}))

print("\nno secret values in logs or PostHog")
secrets = {"LITESTREAM_BUCKET": "bucket-SEKRIT-name-4471", "LITESTREAM_ENDPOINT": "https://SEKRIT-endpoint.example",
           "LITESTREAM_ACCESS_KEY_ID": "AKID-SEKRIT-9931", "LITESTREAM_SECRET_ACCESS_KEY": "sk-SEKRIT-value-0042"}
os.environ.update(secrets)
hosted.backupwatch.WATCH = backupwatch.BackupWatch(read=lambda: None, clock=lambda: t0 + 99_999)
captured.clear()
notes.clear()
store.set_setting(backupwatch.ALERT_NOTE, "0")
store.set_setting(backupwatch.OFF_ALERT_NOTE, "0")
for i in range(3):
    hosted.vitals_once(now=t0 + 99_999 + 60 * i)
hosted.backupwatch.WATCH.started = t0  # long behind, so the email text is made too
alerts.clear()
hosted.backupwatch.WATCH.bad_in_a_row = 1
hosted.vitals_once(now=t0 + 200_000)
dump = repr(captured) + log_buffer.getvalue() + repr(alerts) + repr(hosted.backupwatch.WATCH.last)
check("the heartbeats were sent with the backup fields",
      any(e == "server_heartbeat" and "backup_lag_s" in p for e, p in captured), str([e for e, _ in captured]))
check("an email went (behind)", bool(alerts) and "behind" in alerts[0][0], str(alerts[:1]))
check("no bucket, endpoint or key value in any event, log line or email",
      not any(v in dump for v in secrets.values()), [k for k, v in secrets.items() if v in dump])

print("\nthe drill script")
drill = ROOT / "scripts" / "restore_drill.py"
clean = {k: v for k, v in os.environ.items() if k not in secrets and k not in ("BUCKET_NAME", "AWS_ENDPOINT_URL_S3")}
done = subprocess.run([sys.executable, str(drill)], env=clean, capture_output=True, text=True, timeout=60)
check("with no bucket it fails, saying BACKUP OFF", done.returncode == 1 and "BACKUP OFF" in done.stdout, done.stdout)
done = subprocess.run([sys.executable, str(drill)], env={**clean, "DRILL_SKIP_IF_UNSET": "1"},
                      capture_output=True, text=True, timeout=60)
check("the weekly run with no bucket skips: exit 0 with a BACKUP OFF notice",
      done.returncode == 0 and "::notice" in done.stdout and "BACKUP OFF" in done.stdout, done.stdout)
with tempfile.TemporaryDirectory() as tmp:
    stub = Path(tmp) / "litestream"
    # A litestream that fails and puts every secret it was given in its error.
    stub.write_text('#!/bin/sh\necho "error: s3://$LITESTREAM_BUCKET at $LITESTREAM_ENDPOINT '
                    'key=$LITESTREAM_ACCESS_KEY_ID secret=$LITESTREAM_SECRET_ACCESS_KEY: denied" >&2\nexit 1\n')
    stub.chmod(0o755)
    done = subprocess.run([sys.executable, str(drill)], env={**clean, **secrets, "PATH": f"{tmp}:/usr/bin:/bin"},
                          capture_output=True, text=True, timeout=60)
    out = done.stdout + done.stderr
    check("a failed restore fails the drill", done.returncode == 1 and "restore from the bucket failed" in out, out)
    done = subprocess.run([sys.executable, str(drill)],
                          env={**clean, **secrets, "DRILL_SKIP_IF_UNSET": "1", "PATH": f"{tmp}:/usr/bin:/bin"},
                          capture_output=True, text=True, timeout=60)
    check("with a bucket set, a bad restore fails the weekly run too", done.returncode == 1, done.stdout)
    check("and its error line has every secret value blanked", not any(v in out for v in secrets.values()), out)
for k in secrets:
    os.environ.pop(k, None)

text = (ROOT / "litestream.yml").read_text()
check("litestream.yml serves its metrics on this machine only", 'addr: "127.0.0.1:9090"' in text)
# Jan 2: every second made so many small files that a restore outgrew the weekly drill's 30 minutes.
check("and copies every 10 seconds, not Litestream's default of every second", "sync-interval: 10s" in text)

print()
if failures:
    print(f"{len(failures)} check(s) failed: {', '.join(failures)}")
    raise SystemExit(1)
print("all checks passed")
