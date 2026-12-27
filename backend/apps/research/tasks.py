from .jobs import CONTENT_KIND, SCENARIOS_KIND
from .services import runs, search
from .services.platform import JobContext, job_task


@job_task("research.run")
def run_research(ctx: JobContext, **_payload):
    """Collect signals and synthesize topics for one research run (E02-S02, E02-S04).

    On the soft time limit, or any crash, the run is marked failed and the signals saved so far
    are kept; the job decorator records `timeout` or `server_error` on the job.
    """
    run_id = int(ctx.job.target_id)
    try:
        runs.execute_run(run_id, ctx)
    except Exception:
        runs.fail_on_timeout(run_id)
        raise


@job_task(SCENARIOS_KIND)
def generate_scenarios(ctx: JobContext, brief: str):
    search.generate(ctx, SCENARIOS_KIND, {"brief": brief})


@job_task(CONTENT_KIND)
def generate_content_draft(ctx: JobContext, scenario: dict, scenario_job_id: str, notes: str):
    search.generate(ctx, CONTENT_KIND, {"scenario": scenario, "notes": notes},
                    scenario_job_id=scenario_job_id, scenario_title=scenario["title"])
