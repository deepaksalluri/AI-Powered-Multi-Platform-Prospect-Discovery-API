from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )


class Request(StrictModel):
    query: str = Field(
        min_length=3,
        max_length=300,
    )

    @field_validator("query")
    @classmethod
    def no_controls(cls, value):
        if any(
            ord(character) < 32
            for character in value
        ):
            raise ValueError(
                "Control characters are not allowed"
            )

        return value


class Location(StrictModel):
    city: str | None
    state: str | None
    country: str | None


class Intent(StrictModel):
    interest: str | None
    audience: str
    location: Location

    target_type: Literal[
        "individual",
        "business",
        "either",
    ]

    origin_location: Location | None = None


class Decision(StrictModel):
    index: int
    relevant: bool
    name: str
    name_quote: str
    relevance_quote: str
    location: str | None
    location_quote: str | None
    origin_quote: str | None = None


class Decisions(StrictModel):
    decisions: list[Decision]


class Link(StrictModel):
    platform: Literal[
        "LinkedIn",
        "X",
        "YouTube",
        "Instagram",
        "Facebook",
        "Threads",
        "WhatsApp",
        "Email",
        "Phone",
    ]

    link: str
    source_url: str | None = None


class Prospect(StrictModel):
    name: str
    location: str | None
    social_link: list[Link]
    source_url: str
    evidence_quote: str

    location_evidence: str | None = None
    origin_evidence: str | None = None

    verification: Literal[
        "provider_extracted_unverified_identity",
        "youtube_api_unverified_identity",
    ]

    association_sources: list[str] = Field(
        default_factory=list
    )


class Response(StrictModel):
    success: Literal[True] = True
    query: str
    total_prospects: int
    prospects: list[Prospect]
    intent: Intent
    source_status: dict[str, str]
    limitations: list[str]