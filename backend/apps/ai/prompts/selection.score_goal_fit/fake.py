def build(variables: dict, variant: str | None) -> dict:
    """Deterministic fake (AI section): 40 + id % 50, first suggested format, role educate."""
    return {
        "results": [
            {
                "candidate_id": c["candidate_id"],
                "goal_fit_score": 40 + c["candidate_id"] % 50,
                "rationale": "Fake provider: deterministic goal fit for tests and local runs.",
                "suggested_formats": (c.get("suggested_formats") or ["feed_post"])[:1],
                "suggested_role": "educate",
                "duplicate_of_content_item_id": None,
            }
            for c in variables["candidates"]
        ]
    }
