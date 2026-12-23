from typing import Literal

from pydantic import BaseModel, Field

Format = Literal["reel", "story", "feed_post"]
Role = Literal["attract", "educate", "build_trust", "convert", "engage"]


class GoalFitResult(BaseModel):
    candidate_id: int = Field(description="The candidate_id from the request")
    goal_fit_score: int = Field(ge=0, le=100, description="Fit with this week's audience and goals")
    rationale: str = Field(max_length=600, description="Why, in English, two sentences at most")
    suggested_formats: list[Format] = Field(
        min_length=1, max_length=3, description="Best formats, most suitable first"
    )
    suggested_role: Role = Field(description="The role this piece would play in the week")
    duplicate_of_content_item_id: int | None = Field(
        default=None, description="ID from recent_content it repeats, or null"
    )


class GoalFitOutput(BaseModel):
    results: list[GoalFitResult] = Field(max_length=20, description="One result per candidate")


Output = GoalFitOutput  # the name the gateway's registry check expects (E00-S05 rule 5)
