#!/usr/bin/env bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"

die() { printf '%s\n' "$*" >&2; exit 1; }

help() {
    cat <<'HELP'
Usage: ./deploy.sh [up|init|status|backup|rollback|restore FILE|createsuperuser]

init             Create a private .env.prod with generated credentials.
up (default)     Build and deploy this checkout.
status           Show containers and verify the configured HTTP or HTTPS frontend and API.
backup           Dump PostgreSQL; also copy it to BACKUP_RCLONE_REMOTE if set.
rollback         Activate the previous local release without reversing migrations.
restore FILE     Restore a custom-format dump into a fresh, empty production database.
createsuperuser  Create the first Django admin interactively.
HELP
}

action=${1:-up}
case "$action" in
    -h|--help|help) help; exit 0 ;;
    init)
        [[ ! -e .env.prod ]] || die '.env.prod already exists.'
        python3 - <<'PY'
import secrets
from pathlib import Path

values = {
    "DJANGO_SECRET_KEY": secrets.token_urlsafe(64),
    "SOCIALHUB_ENCRYPTION_KEY": secrets.token_urlsafe(32) + "=",
    "POSTGRES_PASSWORD": secrets.token_urlsafe(40),
}
with Path(".env.prod").open("x") as stream:
    for line in Path("deploy/env.prod.example").read_text().splitlines():
        name = line.partition("=")[0]
        print(f"{name}={values[name]}" if name in values else line, file=stream)
PY
        printf '%s\n' 'Created .env.prod. Set the domain, TLS email, media bucket and AI credentials.'
        exit 0 ;;
    up|status|backup|rollback|restore|createsuperuser) ;;
    *) help >&2; exit 2 ;;
esac

[[ -r .env.prod ]] || die 'Run ./deploy.sh init and fill in .env.prod first.'
[[ $(stat -c '%a' .env.prod) == 600 ]] || die 'Set chmod 600 .env.prod.'
for tool in docker curl python3 flock; do
    command -v "$tool" >/dev/null || die "Install $tool before deploying."
done
docker info >/dev/null || die 'Start Docker Engine and grant this user access to it.'
docker compose version >/dev/null || die 'Install the Docker Compose plugin.'

export COMPOSE_PROJECT_NAME=${COMPOSE_PROJECT_NAME:-socialhub-prod}
export COMPOSE_PARALLEL_LIMIT=${COMPOSE_PARALLEL_LIMIT:-1}
state_dir=".deploy/$COMPOSE_PROJECT_NAME"
[[ $COMPOSE_PROJECT_NAME =~ ^[a-z0-9][a-z0-9_-]*$ ]] || die 'Invalid Compose project name.'
mkdir -p "$state_dir/backups"
exec 9>"$state_dir/lock"
flock -n 9 || die 'Another deployment or backup is in progress.'

active=
previous=
if [[ -f $state_dir/releases ]]; then
    { read -r active; read -r previous || true; } < "$state_dir/releases"
fi
export SOCIALHUB_RELEASE=${active:-bootstrap}
export SOCIALHUB_COMMIT
SOCIALHUB_COMMIT=$(git rev-parse --short=12 HEAD 2>/dev/null || printf 'checkout')

dc() {
    local compose_file="$state_dir/$SOCIALHUB_RELEASE.yaml"
    [[ -f $compose_file ]] || compose_file=compose.prod.yaml
    docker compose --project-directory "$PWD" --env-file .env.prod -f "$compose_file" "$@"
}

dc config -q
domain=$(dc config --format json | python3 -c 'import json, sys; print(json.load(sys.stdin)["services"]["web"]["environment"]["SOCIALHUB_DOMAIN"])')
scheme=$(dc config --format json | python3 -c 'import json, sys; print(json.load(sys.stdin)["services"]["web"]["environment"]["SOCIALHUB_SCHEME"])')
[[ $domain =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ && $domain != socialhub.example.com ]] ||
    die 'Set SOCIALHUB_DOMAIN to an IP address or DNS hostname in .env.prod.'
[[ $scheme == http || $scheme == https ]] || die 'Set SOCIALHUB_SCHEME to http or https in .env.prod.'

request() {
    local insecure=() port=80
    if [[ $scheme == https ]]; then
        port=443
    fi
    # Caddy uses its local CA for HTTPS on IP addresses; this probe only connects to loopback.
    if [[ $scheme == https && $domain =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then
        insecure=(--insecure)
    fi
    curl "${insecure[@]}" --noproxy '*' --resolve "$domain:$port:127.0.0.1" --connect-timeout 4 --max-time 10 "$@"
}

smoke() {
    local origin="$scheme://$domain" attempt html asset headers code
    for ((attempt=0; attempt<36; attempt++)); do
        if request -fsS "$origin/api/v1/health/ready/" 2>/dev/null |
            python3 -c 'import json,sys
try:
    sys.exit(json.load(sys.stdin).get("status") != "ready")
except ValueError:
    sys.exit(1)'; then
            break
        fi
        sleep 5
    done
    if (( attempt == 36 )); then
        printf '%s\n' "$scheme readiness timed out for $origin. Check DNS, ports, and Caddy logs." >&2
        return 1
    fi

    headers=$(request -fsS -D - -o /dev/null "$origin/user/login") || return
    grep -qiE "^x-socialhub-release: $SOCIALHUB_RELEASE[[:space:]]*$" <<< "$headers" || {
        printf "%s\n" "The frontend did not serve release $SOCIALHUB_RELEASE." >&2
        return 1
    }
    html=$(request -fsS "$origin/user/login") || return
    asset=$(printf '%s' "$html" | python3 -c 'import re,sys
match = re.search(r"""src="(/[A-Za-z0-9_.-]+\.[0-9a-f]{8,}\.(?:async\.)?js)["]""", sys.stdin.read())
if not match:
    sys.exit("SPA response has no fingerprinted JavaScript")
print(match[1])') || return
    headers=$(request -fsS -D - -o /dev/null -H 'Accept-Encoding: br, gzip' "$origin$asset") || return
    grep -qi 'cache-control:.*immutable' <<< "$headers" || {
        printf '%s\n' 'Fingerprint cache verification failed.' >&2
        return 1
    }
    grep -qiE '^content-encoding: (br|gzip)' <<< "$headers" || {
        printf '%s\n' 'Static compression verification failed.' >&2
        return 1
    }

    headers=$(request -fsS -D - -o /dev/null "$origin/api/v1/auth/csrf/") || return
    if [[ $scheme == https ]]; then
        grep -qiE '^set-cookie: csrftoken=.*; Secure' <<< "$headers" || return
    else
        grep -qiE '^set-cookie: csrftoken=' <<< "$headers" || return
    fi
    code=$(request -sS -o /dev/null -w '%{http_code}' "$origin/api/v1/__deployment_probe__/") || return
    [[ $code == 404 ]]
}

backup_db() {
    local stamp dump temporary
    stamp=$(date -u +%Y%m%dT%H%M%S%NZ)
    dump="$state_dir/backups/socialhub-$stamp.dump"
    temporary=$(mktemp "$state_dir/backups/.dump.XXXXXX") || return
    if dc exec -T postgres sh -ec 'export PGPASSWORD="$POSTGRES_PASSWORD"; pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom' > "$temporary" &&
        dc exec -T postgres pg_restore --list < "$temporary" >/dev/null; then
        mv -- "$temporary" "$dump" || return
    else
        rm -f -- "$temporary"
        printf '%s\n' 'Database backup failed.' >&2
        return 1
    fi
    printf 'Database backup saved at %s\n' "$dump"
    if [[ -n ${BACKUP_RCLONE_REMOTE:-} ]]; then
        rclone copyto "$dump" "${BACKUP_RCLONE_REMOTE%/}/${dump##*/}" || return
    fi
    find "$state_dir/backups" -maxdepth 1 -type f -name 'socialhub-*.dump' -mtime +14 -delete
}

activate() {
    SOCIALHUB_RELEASE=$1
    local image
    for image in backend render web; do
        docker image inspect "socialhub-$image:$SOCIALHUB_RELEASE" >/dev/null || return
    done
    dc up -d --no-deps --no-build --pull never --wait --wait-timeout 160 backend worker render-worker scheduler web &&
        smoke
}

record_release() {
    printf '%s\n%s\n' "$1" "$2" > "$state_dir/.releases"
    mv -- "$state_dir/.releases" "$state_dir/releases"
    printf 'Release %s is healthy at %s://%s\n' "$1" "$scheme" "$domain"
}

case "$action" in
    up)
        candidate="$(date -u +%Y%m%d%H%M%S%N)-$SOCIALHUB_COMMIT"
        SOCIALHUB_RELEASE=$candidate
        cp -- compose.prod.yaml "$state_dir/$candidate.yaml"
        dc build backend render-worker web
        dc run --rm --no-deps -T web caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
        dc up -d --no-recreate --wait --wait-timeout 120 postgres redis
        dc run --rm --no-deps -T backend python manage.py check --deploy --fail-level WARNING
        backup_db
        dc run --rm --no-deps -T backend python manage.py migrate --noinput
        dc run --rm --no-deps -T backend python manage.py collectstatic --noinput
        if activate "$candidate"; then
            record_release "$candidate" "$active"
        else
            printf '%s\n' 'Candidate failed readiness or frontend/API checks.' >&2
            dc ps >&2 || true
            if [[ -n $active ]] && activate "$active"; then
                printf 'Restored running release %s.\n' "$active" >&2
            else
                printf '%s\n' 'Inspect docker compose logs before retrying.' >&2
            fi
            exit 1
        fi ;;
    rollback)
        [[ -n $previous ]] || die 'No previous healthy release is recorded.'
        if activate "$previous"; then
            record_release "$previous" "$active"
        else
            activate "$active" || true
            die 'Rollback did not pass the frontend/API checks.'
        fi ;;
    status)
        dc ps
        smoke ;;
    backup) backup_db ;;
    restore)
        [[ -z $active ]] || die 'Restore is available in a fresh production project only.'
        [[ $# == 2 && -r $2 ]] || die 'Provide a readable PostgreSQL custom-format dump.'
        dc up -d --no-recreate --wait --wait-timeout 120 postgres redis
        public_tables=$(dc exec -T postgres sh -ec '
            export PGPASSWORD="$POSTGRES_PASSWORD"
            psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT count(*) FROM pg_tables WHERE schemaname = '\''public'\''"
        ')
        [[ $public_tables == 0 ]] || die 'The target database already contains tables.'
        dc exec -T postgres sh -ec '
            export PGPASSWORD="$POSTGRES_PASSWORD"
            pg_restore --single-transaction --no-owner --no-privileges -U "$POSTGRES_USER" -d "$POSTGRES_DB"
        ' < "$2"
        printf '%s\n' 'Database restored. Run ./deploy.sh up to migrate and start the application.' ;;
    createsuperuser)
        [[ -n $active ]] || die 'Deploy the application first.'
        dc exec backend python manage.py createsuperuser ;;
esac
