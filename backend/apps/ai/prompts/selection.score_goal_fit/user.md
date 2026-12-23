## This week's plan

- Objective: {{ plan.objective or "(not set)" }}
- Audience: {{ plan.audience_summary or "(not set)" }}
{% if plan.audience_segments %}- Audience segments:
{% for segment in plan.audience_segments %}  - {{ segment.name }}: {{ segment.description }}
{% endfor %}{% endif %}- Success metrics: {{ plan.success_metrics | join(", ") }}
{% if plan.goals %}- Goals:
{% for goal in plan.goals %}  - {{ goal.metric }} ({{ goal.scope }}{% if goal.format %}, {{ goal.format }}{% endif %}): target {{ goal.target_value }}
{% endfor %}{% endif %}{% if plan.carried_findings %}- Findings carried from last week:
{% for title in plan.carried_findings %}  - {{ title }}
{% endfor %}{% endif %}
## Open slots this week

- By format: {% for format, count in slot_mix.by_format.items() %}{{ format }} {{ count }}{% if not loop.last %}, {% endif %}{% else %}none{% endfor %}
- By role hint: {% for role, count in slot_mix.by_role.items() %}{{ role }} {{ count }}{% if not loop.last %}, {% endif %}{% else %}none{% endfor %}

## Formats

{% for format in formats %}- `{{ format.key }}`: {{ format.description }}
{% endfor %}
## Recent content (last 30 days)

{% for item in recent_content %}- id {{ item.id }} · {{ item.format }} · {{ item.title }}
{% else %}(none)
{% endfor %}
## Candidates

{% for c in candidates %}### candidate_id {{ c.candidate_id }} ({{ c.kind }})

Title: {{ c.title }}
{% if c.summary %}Summary: {{ c.summary }}
{% endif %}{% if c.suggested_formats %}Formats suggested by the source: {{ c.suggested_formats | join(", ") }}
{% endif %}
{% endfor %}
