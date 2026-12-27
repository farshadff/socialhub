"""Job kinds owned by research (E00-S06 rule 1)."""

from .services.platform import register_job_kind

register_job_kind(
    "research.run",
    task="research.run_research",
    queue="default",
    target_type="research_run",
    timeout_seconds=20 * 60,
)

SCENARIOS_KIND = "research.scenarios"
CONTENT_KIND = "research.content_draft"
DRAFT_KINDS = (SCENARIOS_KIND, CONTENT_KIND)

for kind in DRAFT_KINDS:
    register_job_kind(kind, task=kind, queue="default", target_type="research_run",
                      timeout_seconds=5 * 60, conflicts_with=DRAFT_KINDS)
