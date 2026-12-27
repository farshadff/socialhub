"""Topic searches and AI drafts for the research workspace."""

from apps.core.models import JobRun

from ..jobs import CONTENT_KIND, DRAFT_KINDS, SCENARIOS_KIND
from ..models import ResearchRun, SourceKind
from . import platform, runs, sources


def source_configuration(account) -> dict:
    configuration = {}
    for kind in runs.SEARCH_LABELS:
        available, reason = sources.availability(kind, account)
        configuration[kind] = {"available": available, "reason": reason}
    return configuration


def hashtag_for(query: str) -> str:
    value = sources.normalize_value(SourceKind.INSTAGRAM_HASHTAG, query)
    if not query.startswith("#"):
        value = "".join(value.split())
    return value if sources.HASHTAG_RE.fullmatch(value) else ""


def searches(account):
    return ResearchRun.objects.filter(account=account, params__query__isnull=False)


def draft_jobs(run):
    return JobRun.objects.filter(account_id=run.account_id, target_type="research_run",
                                 target_id=str(run.pk), kind__in=DRAFT_KINDS)


def payload(run) -> dict:
    stats = run.stats
    jobs = draft_jobs(run)
    return {
        "id": run.pk,
        "query": run.params["query"],
        "hashtag": run.params.get("hashtag", ""),
        "status": (ResearchRun.Status.FAILED if run.status == ResearchRun.Status.RUNNING
                   and run.job and run.job.status in (JobRun.Status.FAILED, JobRun.Status.CANCELLED)
                   else run.status),
        "job": platform.job_payload(run.job) if run.job_id else None,
        "results": stats.get("results", []),
        "by_source": stats.get("by_source", {}),
        "scenario_job": _latest_job(jobs, SCENARIOS_KIND),
        "content_job": _latest_job(jobs, CONTENT_KIND),
        "scenarios": _latest_job(jobs.filter(status=JobRun.Status.SUCCEEDED), SCENARIOS_KIND),
        "content": _latest_job(jobs.filter(status=JobRun.Status.SUCCEEDED), CONTENT_KIND),
    }


def _latest_job(jobs, kind):
    job = jobs.filter(kind=kind).order_by("-created_at", "-id").first()
    return platform.job_payload(job) if job else None


def generate(ctx, task: str, variables: dict, **metadata):
    from apps.ai.registry import schema_for

    run = ResearchRun.objects.select_related("account").get(pk=ctx.job.target_id)
    evidence = [
        {"source": runs.SEARCH_LABELS[row["kind"]], "title": row["title"],
         "excerpt": row["excerpt"][:500], "date": row["published_at"],
         "metrics": row["metrics"], "url": row["url"]}
        for row in run.stats["results"]
    ]
    ctx.progress(20, "Drafting scenarios" if task == SCENARIOS_KIND else "Writing content")
    output = platform.run_text(
        task, account_id=run.account_id, job_id=ctx.job.pk, schema=schema_for(task),
        variables={"query": run.params["query"], "evidence": evidence,
                   "content_language": run.account.content_language, **variables},
    )
    ctx.succeed({**output.data.model_dump(mode="json"), **metadata})
