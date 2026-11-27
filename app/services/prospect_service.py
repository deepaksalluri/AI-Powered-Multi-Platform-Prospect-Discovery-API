import logging
import re
from collections import Counter

from app.schemas import Prospect, Link
from app.utils.validators import literal_quote, profile_key
from app.services.contacts_service import extract_contacts


logger = logging.getLogger("uvicorn.error")


def _contains_phrase(phrase, text):
    pieces = re.findall(
        r"\w+",
        phrase,
        flags=re.UNICODE,
    )

    if not pieces:
        return False

    pattern = (
        r"(?<!\w)"
        + r"[\s,.\-]+".join(
            re.escape(piece)
            for piece in pieces
        )
        + r"(?!\w)"
    )

    return bool(
        re.search(
            pattern,
            text,
            flags=re.IGNORECASE,
        )
    )


def build_prospects(
    verified,
    decisions,
    intent=None,
):
    output = []
    seen = set()
    counts = Counter()

    for item in decisions.decisions:
        if not item.relevant:
            counts["model_not_relevant"] += 1
            continue

        if item.index < 0 or item.index >= len(verified):
            counts["invalid_index"] += 1
            continue

        source = verified[item.index]

        candidate = source.candidate
        content = source.content

        key = profile_key(candidate.url)

        if not key:
            counts["invalid_profile_url"] += 1
            continue

        if key in seen:
            counts["duplicate_profile"] += 1
            continue

        name = item.name.strip()

        if not (
            2 <= len(name) <= 120
            and item.name_quote == name
            and _contains_phrase(name, candidate.title)
            and _contains_phrase(name, content)
        ):
            counts["name_check_failed"] += 1
            continue

        if not literal_quote(
            item.relevance_quote,
            content,
        ):
            counts["relevance_quote_failed"] += 1
            continue

        location = None

        if item.location and item.location_quote:
            if (
                literal_quote(
                    item.location_quote,
                    content,
                )
                and item.location.casefold()
                in item.location_quote.casefold()
            ):
                location = item.location

        requested_place = None

        if intent is not None:
            requested_place = (
                intent.location.city
                or intent.location.state
                or intent.location.country
            )

        if requested_place and not (
            location
            and item.location_quote
            and _contains_phrase(
                requested_place,
                item.location_quote,
            )
        ):
            counts["location_check_failed"] += 1
            continue

        origin = (
            intent.origin_location
            if intent is not None
            else None
        )

        requested_origin = (
            origin.city
            or origin.state
            or origin.country
        ) if origin else None

        if requested_origin and not (
            literal_quote(
                item.origin_quote,
                content,
            )
            and _contains_phrase(
                requested_origin,
                item.origin_quote,
            )
        ):
            counts["origin_check_failed"] += 1
            continue

        seen.add(key)

        contacts = extract_contacts(
            content,
            source_url=candidate.url,
        )

        output.append(
            Prospect(
                name=name,
                location=location,
                social_link=[
                    Link(
                        platform=candidate.platform,
                        link=candidate.url,
                        source_url=candidate.url,
                    )
                ] + contacts,
                source_url=candidate.url,
                evidence_quote=item.relevance_quote,
                location_evidence=(
                    item.location_quote
                    if location
                    else None
                ),
                origin_evidence=(
                    item.origin_quote
                    if requested_origin
                    else None
                ),
                verification=(
                    "youtube_api_unverified_identity"
                    if source.method == "YouTube channel API"
                    else "provider_extracted_unverified_identity"
                ),
                association_sources=[],
            )
        )

        counts["accepted"] += 1

    # Log aggregate counts only. Do not log names,
    # queries, URLs, or contact details.
    labels = (
        "model_not_relevant",
        "invalid_index",
        "invalid_profile_url",
        "duplicate_profile",
        "name_check_failed",
        "relevance_quote_failed",
        "location_check_failed",
        "origin_check_failed",
        "accepted",
    )

    logger.info(
        "Prospect filtering counts: %s",
        ", ".join(
            f"{label}={counts[label]}"
            for label in labels
        ),
    )

    return output