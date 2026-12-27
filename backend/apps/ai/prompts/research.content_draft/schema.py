from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class Output(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    script: str = Field(min_length=1, max_length=1500,
                        description="Complete script or frame-by-frame post copy")
    caption: str = Field(min_length=1, max_length=600, description="Instagram caption with CTA")
    hashtags: list[Annotated[str, Field(min_length=2, max_length=31)]] = Field(
        max_length=5, description="Relevant hashtags including the leading hash character",
    )
