# Repository instructions

## Production server access

- For authorized production diagnosis and deployment, connect with `ssh socialhub`.
- The production checkout is `/opt/socialhub`. Check the active release and set `SOCIALHUB_RELEASE` from `.deploy/socialhub-prod/releases` before using its production Compose configuration.
- Treat production inspection as read-only unless the user explicitly requests a production change. Never print or copy secrets from `.env.prod`.
- Distinguish production evidence from local workspace state and report connection failures directly.

## Research failure diagnostics

- Durable diagnostics are stored with the research run: `ResearchRun.stats.by_source.<source_id>.error_detail` and `ResearchRun.stats.failure_details`. For all-sources-failed jobs, source IDs and provider diagnostic codes are also in `JobRun.error_detail`.
- Find the job detail through `GET /api/v1/jobs/<job_id>/` or Django admin (`Core → Job runs`). Find per-source details through the ResearchRun detail API/UI. These database records remain available after worker containers restart.
- Worker logs also emit `research_source_failed` or `research_source_crashed` with run, job, and source IDs. From `/opt/socialhub`, use `./deploy.sh status` to inspect the active release, then:

  ```bash
  SOCIALHUB_RELEASE=$(head -n 1 .deploy/socialhub-prod/releases) \
    docker compose --env-file .env.prod -f compose.prod.yaml logs --since=2h --timestamps worker
  ```

- Never log or persist provider raw response bodies, credentials, or the search query as failure detail.

Follow `/home/farshad/.codex/RTK.md` for shell command usage.
