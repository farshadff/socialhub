# Social Hub local development

This is the container-first foundation for the internal Instagram MVP. It currently includes a Django/DRF API, an English Ant Design Pro admin preview, PostgreSQL, Redis, a Celery worker, a separate render worker, and one Celery Beat scheduler.

The standard configuration uses OpenRouter for text and web research, manual Instagram posting, and template-based media production. Image generation is optional and disabled by default. See the [Phase 1 roadmap](docs/ROADMAP.md#current-mvp-status) for the workflow's implementation status.

## Production deployment

Run [deploy.sh](deploy.sh) from this checkout on the new server. See the [deployment guide](deploy/README.md) for first-time setup, backup, and migration.

## Requirements

- Docker Engine with Docker Compose v2
- Enough free memory and disk space for the application and renderer images

Host Python and Node installations are not needed for the documented path.

## First start

From the repository root:

```sh
cp .env.example .env
docker compose up --build -d
docker compose exec backend python manage.py migrate
```

Set `OPENROUTER_API_KEY` in the gitignored `.env`. For an existing installation, also set `SOCIALHUB_AI_TEXT_PROVIDER=openrouter`, `SOCIALHUB_AI_TEXT_MODEL=openai/gpt-5.2`, and `SOCIALHUB_AI_IMAGE_PROVIDER=disabled` for a template-only demo. Apply the environment change with `docker compose up -d --build --force-recreate backend worker render-worker scheduler`. In **Settings → System**, test the text provider. In **Research**, save a web query, run the account’s sources and open the resulting signal links.

To enable optional image generation, set `SOCIALHUB_AI_IMAGE_PROVIDER=openai`, `OPENAI_API_KEY` and `SOCIALHUB_AI_IMAGE_MODEL`. The direct Anthropic text adapter is also available with `SOCIALHUB_AI_TEXT_PROVIDER=anthropic`, an Anthropic model ID and `ANTHROPIC_API_KEY`. Keep credentials in the deployment environment and use the local sample database settings only for development.

The initial image build includes Python/JavaScript dependency installation, Chromium, FFmpeg, and Noto fonts for the render-worker image. The scheduler is a single Compose service. Migrations run explicitly after PostgreSQL is healthy; workers do not race migrations during startup.

Open the dashboard at <http://localhost:5173>. The API is at <http://localhost:8000/api/v1/>. Readiness is at <http://localhost:8000/api/v1/health/ready/>. The Ant Design Pro development server proxies `/api/v1/` requests to Django.

Sign-in is required. Create an admin (who can also use the Django admin at <http://localhost:8000/admin/>); operators are created in the Django admin:

```sh
docker compose exec backend python manage.py createsuperuser
```

For local testing, `docker compose exec backend python manage.py seed_users --password <password>` creates an `admin` and an `operator` user (refused when `DJANGO_DEBUG` is off). Settings → System shows which providers and keys are configured and runs the AI test.

Useful operations:

```sh
docker compose logs -f backend frontend worker render-worker scheduler
docker compose restart
docker compose down
```

`docker compose down` preserves the named PostgreSQL and media volumes. `docker compose down -v` deletes those volumes and their data.

## Services

| Service | Local role | Host address |
| --- | --- | --- |
| `frontend` | Ant Design Pro v6 / Umi Max development server, English UI | `127.0.0.1:5173` |
| `backend` | Django/DRF API and Django admin | `127.0.0.1:8000` |
| `postgres` | Durable application database | `127.0.0.1:5432` |
| `redis` | Celery broker and short-lived coordination | `127.0.0.1:6379` |
| `worker` | Default Celery queue | Internal service only |
| `render-worker` | Isolated `render` queue; Chromium, FFmpeg and Noto fonts included | Internal service only |
| `scheduler` | The one local Celery Beat process | Internal service only |

Database and media use named volumes. Redis is disposable and is not the source of truth. The app containers run as an unprivileged user. The frontend and API ports bind to loopback for local development.

## Dependency and rendering notes

Python dependencies are pinned with hashes in [backend/requirements.lock](backend/requirements.lock); their direct constraints are in [backend/pyproject.toml](backend/pyproject.toml). JavaScript dependencies are pinned in [frontend/package-lock.json](frontend/package-lock.json) and exact package versions in [frontend/package.json](frontend/package.json).

The renderer image provides system Chromium, FFmpeg, and Noto fonts. The browser automation library, final Persian font, and production rendering approach remain subject to the US-004 Persian/rendering spike. This image is a local prerequisite layer, not an accepted rendering benchmark.

The development containers use Django's runserver and Umi Max's dev server. This Compose file is for local development; hosted deployment, secure production settings, secrets injection, and release/rollback are separate work.

## Current API skeleton

- `GET /api/v1/health/live/` confirms the Django process is responding.
- `GET /api/v1/health/ready/` checks PostgreSQL and Redis and returns only dependency status, not connection details.
- `GET /api/v1/auth/csrf/`, `POST /api/v1/auth/login/`, `POST /api/v1/auth/logout/` and `GET /api/v1/auth/me/` sign a user in with a session cookie and CSRF token (E00-S01). Create users with `python manage.py createsuperuser`, in Django admin, or for local work and E2E tests with `python manage.py seed_users --password …` (creates `admin` and `operator`).
- `GET /api/v1/jobs/` and `GET /api/v1/jobs/{id}/` report background jobs (E00-S06).
- Backend tests: `uv pip sync --python backend/.venv backend/requirements-dev.lock`, then `cd backend && .venv/bin/pytest` (SQLite, local-memory cache and eager Celery via `config/settings_test.py`).

## API errors and contract

The current API contract is documented in [docs/openapi.yaml](docs/openapi.yaml). API errors use a Persian safe message, an English machine code, optional field paths, a request ID in both the body and `X-Request-ID`, and a retryability flag. Session-authenticated API views use `403 authentication_required` for an unauthenticated session; permission denials use `403 permission_denied`. New API views require authentication by default; only the API root, the health checks, `/auth/csrf/` and `/auth/login/` are public. Every `POST`, `PUT`, `PATCH` and `DELETE` needs `X-CSRFToken`, otherwise `403 csrf_failed`.

The panel calls Django through the same-origin `/api/v1/` proxy.

## Versions checked for this scaffold

The initial compatible set is Python 3.14, Django 6.1.3, Django REST framework 3.18.3, Celery 5.6.2, Node 24.20.0, React 19.3.1, Umi Max 4, Ant Design 6, and Ant Design Pro 6.0.3. The Pro frontend was taken from upstream commit `42f2cb1d303380909ea04c73b5e60679d09c321a`.
