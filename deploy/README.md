# Deploy Social Hub

Use a fresh Linux host with Docker Engine, Docker Compose v2.24 or later, Bash, Python 3, curl, and flock. For a small pilot with Chromium and FFmpeg, start with 4 vCPU, 8 GB RAM, and 80 GB SSD. Point the DNS A record and any AAAA record at this host. Open inbound TCP 80 and 443 and allow UDP 443 for HTTP/3. The script uses those ports directly. Install Docker from its official repository and let your deploy account use it.

Copy this checkout to the new server and run these commands in its root:

```bash
./deploy.sh init
editor .env.prod
./deploy.sh
./deploy.sh createsuperuser
```

Fill in `SOCIALHUB_DOMAIN`, `SOCIALHUB_TLS_EMAIL`, the private S3 bucket and its credentials, `OPENROUTER_API_KEY`, and the text and image model IDs. Caddy issues and renews the certificate using public DNS. The bucket must be reachable over HTTPS from the host and from operators' browsers. Allow `GET` and `HEAD` from the panel origin in the bucket CORS settings. Keep `.env.prod` private and retain its credentials in your password manager.

For a temporary demo without a domain, set `SOCIALHUB_DOMAIN` to the server's public IP and `SOCIALHUB_SCHEME=http`. Open `http://<server-ip>/`. Caddy, Django redirects, CSRF, cookies and local media URLs use HTTP in this mode; port 80 serves the app without an HTTPS redirect. HTTP does not encrypt logins, session cookies, API traffic or uploaded content, so use test accounts and test data only. Set `SOCIALHUB_SCHEME=https` again before using real accounts or credentials.

For temporary MVP testing without S3, set `SOCIALHUB_MEDIA_ALLOW_LOCAL_FALLBACK=true` in `.env.prod`. When all three S3 values (`SOCIALHUB_S3_BUCKET`, `SOCIALHUB_S3_ACCESS_KEY_ID`, and `SOCIALHUB_S3_SECRET_ACCESS_KEY`) are empty, the app uses a persistent Docker media volume shared by the API and workers, and Caddy serves files from `/media/`. These URLs are public to anyone who has the link, so use this mode only with test content. Files written locally are not copied to S3 automatically when you later configure a bucket.

The script builds local release images, backs up PostgreSQL before migration, collects Django static files, and starts the API, workers, and web server. It checks Django's production settings before activating a candidate. The configured HTTP or HTTPS check verifies the target release, same-origin API readiness, CSRF cookies, SPA routing, compression, cache headers, and API 404s. The first build downloads Chromium, FFmpeg, and the dependency locks. Subsequent builds reuse Docker's cached layers.

Caddy serves the static Umi build with Brotli or gzip and caches fingerprinted JS and CSS for one year. HTML revalidates on reload. Gunicorn serves Django, and only Caddy publishes host ports. Postgres, media, persistent Redis, Caddy's certificate store, and scheduler state use named volumes. The render worker runs one task at a time with bounded CPU and memory.

## Move existing data

For a fresh install, skip this section. For a migration, stop writes and periodic work on the old host before taking the final dump. Transfer the PostgreSQL dump privately. Copy existing media into the target bucket using the same object keys, and retain the previous `SOCIALHUB_ENCRYPTION_KEY` if the database contains encrypted Instagram tokens. Keep the old host available until you verify the new deployment, with its scheduler and producers stopped.

After editing `.env.prod` and before the first deployment on the new host:

```bash
./deploy.sh restore /path/to/socialhub.dump
./deploy.sh
```

Restore accepts a PostgreSQL custom-format dump and checks that the destination is empty. Check existing account access, open a real media preview, and run an upload and a render before switching operator traffic. The deployment smoke check has no real user or provider credentials.

## Operations

```bash
./deploy.sh status
./deploy.sh backup
./deploy.sh rollback
```

Run deployments during a quiet window for uploads and renders. Schema migrations must support the previous app release: rollback restores its images and Compose definition using the current production settings and database. Keep the current and previous images, per-release static volumes, and `.deploy/` state. A Docker prune can remove unused rollback images and volumes. A schema restore is an explicit operation on a fresh project.

Schedule daily backups via cron as the deploy account. Configure a private off-host rclone destination, for example:

```cron
30 2 * * * cd /opt/socialhub && BACKUP_RCLONE_REMOTE=offsite:socialhub/db ./deploy.sh backup
```

Local dumps are retained for 14 days. Set independent retention on the remote and enable bucket versioning or replication for media. Rehearse restoring the database and opening media on a scratch system before relying on backups.

For current container logs, run the following command from the checkout with the active release:

```bash
SOCIALHUB_RELEASE=$(head -n 1 .deploy/socialhub-prod/releases) \
  docker compose --env-file .env.prod -f compose.prod.yaml logs --tail=100 web backend worker render-worker scheduler
```

Research failure diagnostics are also stored in PostgreSQL. `GET /api/v1/jobs/<job_id>/` returns `error_code` and `error_detail`; the ResearchRun detail response contains each source's `error_detail` and `stats.failure_details`. These records survive worker restarts. Worker log events `research_source_failed` and `research_source_crashed` include run, job and source IDs for correlation. Keep provider raw responses, credentials and search queries out of these diagnostics.

Before opening access, remeasure cold sign-in from an operator's network and API latency while an upload and render run together. A successful deployment smoke check verifies the release infrastructure. Use the [MVP roadmap](../docs/ROADMAP.md) to verify which workflows are ready for operators.
