from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=90, description="Short concept title")
    format: Literal["reel", "story", "feed_post"] = Field(description="Recommended format")
    direction: str = Field(min_length=1, max_length=600,
                           description="Angle, hook, and creative beats")


class Output(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenarios: list[Scenario] = Field(min_length=3, max_length=3,
                                     description="Three distinct scenario options")
