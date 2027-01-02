# Recovering the hosted server

Everything people have connected lives in one SQLite database on one Fly
volume (`garmin_data`, mounted at `/data`, app `garmin-mcp-1b4387`): every
account, every Claude and ChatGPT token, every Garmin session, and every link
to Garmin's official API. Losing it signs everyone out. Losing an official
link is worse: while Garmin's limit on new connections is full, that person
can't link again until Garmin raises it.

No secret values belong in this file. The repository is public.

## What protects it

| Protection | What it covers | How much can be lost |
|---|---|---|
| Fly's daily volume snapshots, kept 30 days | Volume lost or damaged; a bad day | Up to a day |
| A snapshot taken by every deploy, just before it | A deploy that damages data | Minutes |
| Litestream, copying every change off Fly (once set up, below) | Volume, machine or Fly account lost | Up to about 10 seconds |
| The server refuses to start with the wrong key | A mistyped or replaced `GARMIN_MCP_SECRET` | Nothing: it stops instead |
| Ending an official link takes two calls | An accidental `garmin_official` disconnect | Nothing without the second call |

A day-old copy is weaker than it looks: Garmin replaces sign-in tokens as they
refresh, so some of a day's old tokens no longer work and those people have to
sign in again. That's why Litestream matters.

## The key: keep a copy off Fly

`GARMIN_MCP_SECRET` encrypts every stored session, token and email. Without
the exact key the database was written with, every backup is unreadable. It
exists only in Fly's secrets, so keep a copy in a password manager:

```sh
fly ssh console -a garmin-mcp-1b4387 -C 'printenv GARMIN_MCP_SECRET'
```

Run that on your own computer and paste the value into the password manager.
Never set a new value: the server refuses to start with a key that can't open
what's stored, and a new key would sign everyone out.

The other settings can be got back from elsewhere: the official API's client
ID and secret from Garmin's developer portal and GitHub's repository secrets
(which the deploy stages onto Fly each time), the sign-in relay from IPRoyal,
the analytics key from PostHog, mail keys from Resend. A copy of the relay
address (`GARMIN_MCP_LOGIN_PROXY`) in the password manager saves a hunt.

## Setting up off-site backup (Litestream)

Litestream is in the image and does nothing until a bucket is set. Until then
every heartbeat says `backup: "off"`, the log says `BACKUP OFF` at each start,
and support gets a "Daash backup is OFF" email once a day. Once a bucket is
set, a "Daash backup is N minutes behind" email goes if Litestream stops
copying for over 15 minutes, repeating every 6 hours. Everything below
is run from your own computer, once. Replace `<bucket-name>` with a name of your
own (bucket names are global, so make it unlikely to be taken). Never paste a
key into this file, an issue or a PR: the repository is public.

### 1. Make the bucket and set the server's secrets

Pick one.

**A. Tigris (quickest).** Fly makes the bucket and sets the secrets itself:

```sh
fly storage create -a garmin-mcp-1b4387 -n <bucket-name>
```

It prints the four values once and sets them as secrets on the app:
`BUCKET_NAME`, `AWS_ENDPOINT_URL_S3`, `AWS_ACCESS_KEY_ID`,
`AWS_SECRET_ACCESS_KEY`. Copy them into the password manager now. Setting them
restarts the machine, and `scripts/start.sh` then starts the server under
`litestream replicate` with nothing else to set. Tigris is a separate storage
service but runs on Fly's infrastructure and is billed through Fly, so it
covers a lost volume or machine better than it covers losing the Fly account.

**B. Cloudflare R2 (off Fly entirely).** In the Cloudflare dashboard: R2,
Create bucket `<bucket-name>` (or `npx wrangler r2 bucket create <bucket-name>`),
then R2, Manage API tokens, Create API token with **Object Read & Write**,
scoped to that bucket only. Note the access key ID, the secret, and your
account ID. Then:

```sh
fly secrets set -a garmin-mcp-1b4387 \
  LITESTREAM_BUCKET=<bucket-name> \
  LITESTREAM_ENDPOINT=https://<account-id>.r2.cloudflarestorage.com \
  LITESTREAM_ACCESS_KEY_ID=<access key id> \
  LITESTREAM_SECRET_ACCESS_KEY=<secret> \
  LITESTREAM_REGION=auto
```

This also restarts the machine. Put the values in the password manager.

Either way, the first start uploads a full copy of the database (about 1 GB)
before the next change; that takes a minute or two and doesn't hold the server
up. On a volume that already has a database, the restore step never touches
it.

### 2. Confirm it is replicating

Within five minutes of the restart:

```sh
# Litestream's own lines: "replicating to", then "snapshot written",
# then a "wal segment written" about once a minute.
fly logs -a garmin-mcp-1b4387 --no-tail | grep -i -E 'litestream|replicating|snapshot written|wal segment'

# What is in the bucket, from the machine itself.
fly ssh console -a garmin-mcp-1b4387 -C "sh -c 'if [ -z \"\$LITESTREAM_BUCKET\" ]; then export LITESTREAM_BUCKET=\$BUCKET_NAME LITESTREAM_ENDPOINT=\$AWS_ENDPOINT_URL_S3 LITESTREAM_ACCESS_KEY_ID=\$AWS_ACCESS_KEY_ID LITESTREAM_SECRET_ACCESS_KEY=\$AWS_SECRET_ACCESS_KEY; fi; LITESTREAM_REGION=\${LITESTREAM_REGION:-auto} litestream snapshots -config /app/litestream.yml /data/garmin-mcp.sqlite3'"
```

The second should list one snapshot made in the last few minutes. Then in
PostHog (project "Default project"), `server_heartbeat` should show
`backup` = `ok` and `backup_lag_s` under 120 on every beat. Without the
"BACKUP OFF" line in the log, no more backup emails should come.

`backup_lag_s` needs the deploy that adds it (the heartbeat field and
Litestream's metrics address arrived together). If you make the bucket before
that deploy, Litestream still replicates; the field just shows up after.

### 3. Give the weekly drill read access

The **Restore drill** workflow restores the newest copy on a GitHub runner
every Monday. It reads the bucket with repository secrets. A read-only key
is best (Tigris dashboard: `fly storage dashboard <bucket-name>`, Access keys,
read-only on this bucket; R2: a second API token with **Object Read only**).
Reusing the server's key works too. Each command asks for the value and
doesn't echo it:

```sh
R=Bartolome69/garmin-mcp
gh secret set LITESTREAM_BUCKET -R $R              # <bucket-name>
gh secret set LITESTREAM_ENDPOINT -R $R            # Tigris: https://fly.storage.tigris.dev  R2: https://<account-id>.r2.cloudflarestorage.com
gh secret set LITESTREAM_ACCESS_KEY_ID -R $R
gh secret set LITESTREAM_SECRET_ACCESS_KEY -R $R
gh workflow run restore-drill.yml -R $R
gh run watch -R $R "$(gh run list -R $R --workflow restore-drill.yml --limit 1 --json databaseId -q '.[0].databaseId')"
```

The `offsite` job should print the restored size, `PRAGMA integrity_check: ok`,
the users and oauth_tokens counts, and the newest change's age in minutes,
and end with "Restore drill passed". Until these secrets are set, the Monday
run passes with a "BACKUP OFF" notice on the run (Actions shows it as an
annotation) instead of failing every week; a run by hand fails with "BACKUP
OFF". Once they're set, a bad or stale restore fails either way.

## When something goes wrong

**The server crashed or restarted.** Nothing to recover: the database is on
the volume. Fly restarts it. Look at the **Server error lines** workflow for
why.

**It won't start, and the log says `GARMIN_MCP_SECRET can't open any stored
session`.** The key changed. Set it back to the copy in the password manager:
`fly secrets set -a garmin-mcp-1b4387 GARMIN_MCP_SECRET=<the stored value>`.
Nothing was lost; it stopped before touching anyone.

**A deploy broke Daash, but the data is fine.** Deploy the commit before it:
[ROLLBACK.md](ROLLBACK.md).

**A deploy damaged the data.** Restore the snapshot that deploy took (it's
the newest one from just before the deploy's time) with the volume swap
below.

**The volume is lost or the database is damaged.** With Litestream set up:
make an empty volume and swap it in (below); the server restores itself from
the bucket as it starts. If that restore can't read the bucket (bad keys,
storage down), the log says `RESTORE FAILED (try N)` every 30 seconds and the
server does **not** start, so no empty database is ever made (one would stop
the next restore and be copied to the bucket as the newest copy). Daash is
down meanwhile and Fly's health check fails. It recovers by itself: once the
bucket answers, the next try restores and the server starts. If the keys are
wrong, set the right ones with `fly secrets set -a garmin-mcp-1b4387 ...`
(that restarts the machine, which tries again at once). If a failed restore
left a file behind (possibly half a database), it stops instead of retrying:
move that file aside, keep it, and restart the machine. Without it: swap in a volume made from the newest
snapshot.

**The Fly account or app is lost.** Make a new app with a `garmin_data`
volume, set the secrets from the password manager and GitHub, set the
Litestream secrets, and deploy: it restores from the bucket. Claude and
ChatGPT connect by the address `mcp.garmin.daash.run`, so point that domain
at the new app.

**Someone's official link was ended by mistake.** It can't be restored from a
backup: Garmin has ended it at their end too. They can link again once Garmin
raises the limit.

### The volume swap

A machine keeps its volume, so a restore puts a new machine on a new volume.
Stop the old machine first so the two never both take sign-ins.

```sh
APP=garmin-mcp-1b4387
fly volumes list -a $APP                       # the live garmin_data volume
fly volumes snapshots list <volume-id>         # pick a snapshot by its time
fly volumes create garmin_data -a $APP --region lhr --size 3 \
  --snapshot-id <snapshot-id>                  # or no --snapshot-id: empty, for Litestream
fly machine list -a $APP                       # the live machine's id
fly machine stop <machine-id> -a $APP
fly machine clone <machine-id> -a $APP --attach-volume <new-volume-id>:/data
```

Check the new machine serves (`https://garmin-mcp-1b4387.fly.dev/` and a
question in Claude), then `fly machine destroy <old-machine-id> -a $APP`.
Keep the old volume for a week before `fly volumes destroy`.

This has not been rehearsed end to end. The drill proves a snapshot becomes a
volume and a copy of the database opens with the key; it doesn't swap the
live machine.

## The drill

The **Restore drill** workflow runs every Monday and can be run by hand
(Actions, Restore drill, Run workflow). Nothing in it writes to the server
or the bucket, and nothing talks to Garmin.

- `offsite` (weekly and by hand): on a GitHub runner, restores the newest copy
  from the bucket into a temp dir, runs `PRAGMA integrity_check`, counts users
  and oauth_tokens, and fails if the newest change in the bucket is over an
  hour old. With no bucket secret set, a run by hand fails and the weekly run
  skips with a "BACKUP OFF" notice. Prints counts and ages only; any litestream
  error has bucket, endpoint and key values blanked.
- `selftest` (each pull request that touches the backup, and by hand): the
  same drill against a throwaway MinIO on the runner with a seeded database of
  made-up rows, plus checks that a too-old copy and wrong keys fail and that
  no secret value is printed.
- `on_fly` (by hand, tick "Also run the on-Fly checks"): copies the live
  database aside on the server and checks the key opens its sessions, and
  makes a volume from the newest snapshot, then deletes it.

Run it by hand after any change to how the server stores or backs up its
data.

## Never

- Set a new `GARMIN_MCP_SECRET`.
- Delete the `garmin_data` volume, or restore over a working database without
  a fresh snapshot first.
- End someone else's official link, or end your own while Garmin's limit is
  full unless it's deliberate.
- Run anything against a restored copy that refreshes Garmin sessions while
  the live server is running: Garmin would replace the live tokens.
