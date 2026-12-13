#!/bin/sh
# Starts the hosted server, under Litestream when off-site backup is set up.
#
# With LITESTREAM_BUCKET set (a Fly secret, with its keys), Litestream copies
# every change to the database to that bucket as it happens, and runs the
# server as its child. On an empty volume (a lost or replaced one) it first
# brings the database back from the bucket; on a volume that has one, it
# never touches it. Without LITESTREAM_BUCKET the server starts as it always
# did. See docs/RECOVERY.md.
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export GARMIN_MCP_DB="${GARMIN_MCP_DB:-/data/garmin-mcp.sqlite3}"
CONFIG="${LITESTREAM_CONFIG:-/app/litestream.yml}"

# A Tigris bucket made with `fly storage create -a <app>` sets its own secrets
# (BUCKET_NAME, AWS_ENDPOINT_URL_S3, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY).
# Use them when the LITESTREAM_* ones aren't set, so making the bucket is all
# it takes.
if [ -z "${LITESTREAM_BUCKET:-}" ] && [ -n "${BUCKET_NAME:-}" ] && [ -n "${AWS_ENDPOINT_URL_S3:-}" ]; then
  export LITESTREAM_BUCKET="$BUCKET_NAME"
  export LITESTREAM_ENDPOINT="$AWS_ENDPOINT_URL_S3"
  export LITESTREAM_ACCESS_KEY_ID="${AWS_ACCESS_KEY_ID:-}"
  export LITESTREAM_SECRET_ACCESS_KEY="${AWS_SECRET_ACCESS_KEY:-}"
  export LITESTREAM_REGION="${LITESTREAM_REGION:-auto}"
fi
# The web process and the background worker side by side (garmin_mcp/supervise.py).
# GARMIN_MCP_WORKER=inline runs the web process alone, with the background jobs
# on its own threads as before Nov 25: the way back if the worker misbehaves.
if [ "${GARMIN_MCP_WORKER:-separate}" = "inline" ]; then
  SERVER="python -m garmin_mcp.hosted"
else
  SERVER="python -m garmin_mcp.supervise"
fi

if [ -n "${LITESTREAM_BUCKET:-}" ]; then
  export LITESTREAM_REGION="${LITESTREAM_REGION:-auto}"
  export LITESTREAM_ENDPOINT="${LITESTREAM_ENDPOINT:-}"
  # With no database on the volume this restores it from the bucket; with one,
  # it's a no-op (-if-db-not-exists). A restore can only fail on an empty
  # volume, when the bucket can't be read (unreachable, bad keys). Then the
  # server is NOT started: it would create an empty database, the next start
  # would skip the restore because a file exists, and Litestream would copy the
  # empty database to the bucket as the newest copy. Instead it keeps trying,
  # so the volume stays empty and the restore happens by itself once the
  # bucket answers. Fly sees the health check fail meanwhile.
  RETRY_S="${RESTORE_RETRY_S:-30}"
  tries=0
  until litestream restore -config "$CONFIG" -if-db-not-exists -if-replica-exists "$GARMIN_MCP_DB"; do
    tries=$((tries + 1))
    if [ -e "$GARMIN_MCP_DB" ]; then
      echo "RESTORE FAILED and left a possibly partial $GARMIN_MCP_DB: refusing to start on it. Move it aside (keep it) and restart the machine to restore again, or restore by hand (docs/restore.md)." >&2
      exit 1
    fi
    echo "RESTORE FAILED (try $tries): could not read the backup bucket (unreachable or bad keys) and there is no database on the volume. The server is NOT running, so no empty database is made. Retrying every ${RETRY_S} s: it restores and starts by itself once the bucket answers. If the keys are wrong, set the right ones with fly secrets set (that restarts the machine, which retries at once). See docs/RECOVERY.md." >&2
    if [ -n "${RESTORE_MAX_TRIES:-}" ] && [ "$tries" -ge "$RESTORE_MAX_TRIES" ]; then
      exit 1  # tests only; on the server it keeps trying
    fi
    sleep "$RETRY_S"
  done
  exec litestream replicate -config "$CONFIG" -exec "$SERVER"
fi

# Said loudly: without a bucket every copy of the database is on Fly (docs/RECOVERY.md).
echo "BACKUP OFF: no Litestream bucket set (LITESTREAM_BUCKET, or a Tigris bucket from fly storage create); nothing is copied off Fly. See docs/RECOVERY.md." >&2
exec $SERVER
