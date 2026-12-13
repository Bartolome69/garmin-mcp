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
  if ! litestream restore -config "$CONFIG" -if-db-not-exists -if-replica-exists "$GARMIN_MCP_DB"; then
    # Only reachable with no database on the volume (-if-db-not-exists), so
    # the bucket couldn't be read: unreachable, bad keys. Crash-looping helps
    # nobody, so start anyway, unless the failed restore left a file behind,
    # which may be half a database: then stop rather than serve it.
    if [ -e "$GARMIN_MCP_DB" ]; then
      echo "RESTORE FAILED and left a possibly partial $GARMIN_MCP_DB: refusing to start on it. Move it aside and restart, or restore by hand (docs/restore.md)." >&2
      exit 1
    fi
    # Without Litestream: replicating a new, empty database would make it the
    # newest copy in the bucket, and the next restore would pick it over the
    # good one. backup_lag_s then climbs and the "behind" email goes.
    echo "RESTORE FAILED: could not read the backup bucket (unreachable or bad keys) and there is no database on the volume. Starting the server on an EMPTY database, WITHOUT off-site backup, so the good copy in the bucket is left alone. Fix the bucket secrets and restart to restore (docs/restore.md)." >&2
    exec $SERVER
  fi
  exec litestream replicate -config "$CONFIG" -exec "$SERVER"
fi

# Said loudly: without a bucket every copy of the database is on Fly (docs/RECOVERY.md).
echo "BACKUP OFF: no Litestream bucket set (LITESTREAM_BUCKET, or a Tigris bucket from fly storage create); nothing is copied off Fly. See docs/RECOVERY.md." >&2
exec $SERVER
