# Deploying My Accountant to a server

One small Linux server (tested target: AWS Lightsail, Mumbai, Ubuntu 24.04, 2 GB) runs everything with Docker:

| Service | What it does |
|---|---|
| `web` | Caddy: serves the built screens, passes `/api` to the API, gets and renews the HTTPS certificate |
| `api` | FastAPI with 2 uvicorn workers; runs migrations on start (never the demo seed) |
| `worker` | Celery: long jobs (Zoho reads, GST audits, reconciliations), 2 at a time |
| `db` | PostgreSQL 16, tuned for 2 GB |
| `redis` | job queue |
| `backup` | nightly database dump (kept 14 days) + a copy of the uploaded files, in `./backups` |

## 1. First deploy

On the server (as `ubuntu`, Docker installed, ports 22/80/443 open):

```bash
git clone https://github.com/Sreshta-Global/my-accountant.git ~/my-accountant
cd ~/my-accountant && git checkout <branch>
cp .env.example .env && chmod 600 .env
# fill .env: every secret from  openssl rand -hex 32
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps        # all "running", api "healthy"
curl -s http://localhost/api/health                   # {"ok":true}
```

**Before the domain points here,** set `APP_DOMAIN=:80` and `PUBLIC_URL=http://<server IP>` to test on plain HTTP.
**For HTTPS,** point the domain's DNS at the server (an `A` record, e.g. `app` → the static IP), then set
`APP_DOMAIN=app.example.com`, `PUBLIC_URL=https://app.example.com`, `ACME_EMAIL=…` and run `up -d` again.
Caddy gets the certificate itself within a minute. If Cloudflare is put in front later, use SSL mode **Full (strict)**.

A fresh database has no users. Either restore a backup (section 3), or create the first firm and admin with
`docker compose -f docker-compose.prod.yml exec api python scripts/seed.py` and change its password straight away.

## 2. Update to a newer version

```bash
cd ~/my-accountant
docker compose -f docker-compose.prod.yml exec backup bash /backup.sh now   # backup first
git pull
docker compose -f docker-compose.prod.yml up -d --build                     # migrations run on start
docker compose -f docker-compose.prod.yml up -d --force-recreate backup           # the backup job reads deploy/backup.sh from a bind mount; recreate it so a changed script is used
```

## 3. Move the data from another machine (e.g. the Mac)

On the old machine, stop the app so nothing changes, then:

```bash
pg_dump -Fc my_accountant -f my_accountant.dump
tar -czf uploads.tgz -C ~/my-accountant-gst/backend/var uploads      # wherever MA_STORAGE_DIR points
scp my_accountant.dump uploads.tgz ubuntu@<server>:~/
```

On the server:

```bash
cd ~/my-accountant
C="docker compose -f docker-compose.prod.yml"
$C stop api worker web
$C up -d db
# empty database with the two roles, then restore into it
$C exec -T db dropdb -U postgres --if-exists my_accountant
$C run --rm --no-deps api scripts/create_db.sh
$C exec -T db pg_restore -U postgres --no-owner --role=myacc_owner --exit-on-error -d my_accountant < ~/my_accountant.dump
# uploaded files
$C run --rm --no-deps -v ~/uploads.tgz:/tmp/uploads.tgz:ro api sh -c "tar -xzf /tmp/uploads.tgz -C /data"
# Zoho secrets were encrypted with the old machine's key: re-encrypt them with this server's key.
# OLD_KEY is the old MA_ENCRYPTION_KEY, or if it had none, "derived:" + its MA_JWT_SECRET
# (the built-in default is dev-only-change-me-in-every-real-environment).
$C run --rm --no-deps -e OLD_KEY='derived:<old jwt secret>' api python scripts/rekey_secrets.py
$C up -d
```

Then in the Zoho API console (the firm's Server-based client) add the redirect URI
`<PUBLIC_URL>/api/zoho/callback` and homepage `<PUBLIC_URL>`. Existing Zoho connections keep working; a new sign-in needs this.
Users sign in again (new login secret). Keep the old machine's copy until the server has been checked.

`--role=myacc_owner` keeps every table owned by the schema owner, and the dump carries the row-level security
policies and the grants to `myacc_app`, so tenant isolation is the same as before.

## 4. Restore a backup on the server

```bash
C="docker compose -f docker-compose.prod.yml"
$C stop api worker
$C exec -T db dropdb -U postgres my_accountant
$C run --rm --no-deps api scripts/create_db.sh
$C exec -T db pg_restore -U postgres --no-owner --role=myacc_owner --exit-on-error -d my_accountant < backups/my_accountant-YYYYMMDD-HHMM.dump
$C run --rm --no-deps --user root -v $PWD/backups/uploads:/b:ro api sh -c "rm -rf /data/uploads/* && cp -a /b/. /data/uploads/ \
  && find /data/uploads -name '*.gone' | while read -r f; do mv \"\$f\" \"\${f%.gone}\"; done"
$C up -d
```

`backups/uploads` holds each uploaded file once. A file deleted in the app stays there as `NAME.gone` for 14 days, so any
kept database backup can be restored with its files. (Backups before 27-Dec-2026 are `uploads-*.tgz`: `tar -xzf` them into `/data`.)

Backups in `./backups` live on the same disk. Also turn on Lightsail **automatic snapshots**, and copy `./backups`
off the server now and then (e.g. `scp`, or `aws s3 sync` to a bucket in ap-south-1).

## 5. Change secrets

- **Database passwords:** change `MYACC_OWNER_PASSWORD` / `MYACC_APP_PASSWORD` in `.env`, then `up -d`: the API's start
  script sets the roles to the new values. (`POSTGRES_PASSWORD` only applies when the database volume is first created;
  to change it, `ALTER ROLE postgres PASSWORD …` inside `db` as well.)
- **`MA_JWT_SECRET`:** change and `up -d`; everyone signs in again.
- **`MA_ENCRYPTION_KEY`:** run `scripts/rekey_secrets.py` with `OLD_KEY` set to the previous value right after changing it.

## Logs and checks

```bash
docker compose -f docker-compose.prod.yml logs -f --tail=100 api worker web
docker compose -f docker-compose.prod.yml logs backup      # last backups
free -h; df -h /                                           # memory and disk
```

## Other apps on the same server

Caddy also serves other apps kept in their own folders (e.g. Work Tracker in `~/work-tracker`). Each has one file in
`~/caddy-sites/*.caddy` (another folder: set `CADDY_SITES` in `.env`) and joins the Docker network `edge`, where only
Caddy can reach it. Make the folder before the first update to this version: `mkdir -p ~/caddy-sites`. After changing
a file there: `docker compose -f docker-compose.prod.yml exec web caddy reload --config /etc/caddy/Caddyfile`.
