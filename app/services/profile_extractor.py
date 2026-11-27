"""
Bounded profile retrieval using fixed provider APIs only.

The application never fetches candidate URLs directly.
"""

from dataclasses import dataclass, replace

import httpx

from app.services.search_service import Candidate
from app.utils.validators import profile_url, profile_key


@dataclass(frozen=True)
class VerifiedCandidate:
    candidate: Candidate
    content: str
    method: str


async def extract_profiles(
    client,
    settings,
    candidates,
):
    results = []
    statuses = {}

    youtube_candidates = [
        candidate
        for candidate in candidates
        if candidate.source == "YouTube API"
    ][:20]

    if youtube_candidates and settings.youtube_key:
        ids = [
            candidate.url.rsplit("/", 1)[-1]
            for candidate in youtube_candidates
        ]

        try:
            response = await client.get(
                "https://www.googleapis.com/youtube/v3/channels",
                headers={
                    "x-goog-api-key": settings.youtube_key,
                },
                params={
                    "part": "snippet",
                    "id": ",".join(ids),
                    "maxResults": 20,
                },
            )

            if response.status_code != 200:
                statuses["YouTube profile verification"] = (
                    f"unavailable: HTTP {response.status_code}"
                )

            else:
                items = response.json().get(
                    "items",
                    [],
                )

                by_id = {
                    item.get("id"): item
                    for item in items
                    if isinstance(item, dict)
                }

                for candidate in youtube_candidates:
                    channel_id = candidate.url.rsplit(
                        "/",
                        1,
                    )[-1]

                    item = by_id.get(
                        channel_id,
                        {},
                    )

                    snippet = item.get(
                        "snippet",
                        {},
                    )

                    title = snippet.get("title")
                    description = snippet.get("description")

                    if (
                        isinstance(title, str)
                        and title.strip()
                        and isinstance(description, str)
                    ):
                        updated = replace(
                            candidate,
                            title=title[:300],
                            snippet=description[:4000],
                        )

                        results.append(
                            VerifiedCandidate(
                                updated,
                                (title + "\n" + description)[:5000],
                                "YouTube channel API",
                            )
                        )

                confirmed = sum(
                    1
                    for item in results
                    if item.method == "YouTube channel API"
                )

                statuses["YouTube profile verification"] = (
                    f"ok: {confirmed} channels returned by API; "
                    "identity and relevance remain unverified"
                )

        except (
            httpx.HTTPError,
            ValueError,
            TypeError,
            AttributeError,
        ):
            statuses["YouTube profile verification"] = (
                "unavailable: network or invalid provider response"
            )

    candidates_web = [
        candidate
        for candidate in candidates
        if (
            candidate.source != "YouTube API"
            and profile_url(candidate.url)
        )
    ][:20]

    if candidates_web and settings.tavily_key:
        try:
            response = await client.post(
                "https://api.tavily.com/extract",
                headers={
                    "Authorization": (
                        "Bearer " + settings.tavily_key
                    ),
                },
                json={
                    "urls": [
                        candidate.url
                        for candidate in candidates_web
                    ],
                    "extract_depth": "basic",
                    "format": "text",
                    "include_images": False,
                },
            )

            if response.status_code != 200:
                statuses["Public profile extraction"] = (
                    f"unavailable: HTTP {response.status_code}"
                )

            else:
                body = response.json()
                by_url = {}

                for item in body.get("results", []):
                    if not isinstance(item, dict):
                        continue

                    parsed = profile_url(
                        item.get("url", "")
                    )

                    content = item.get("raw_content")

                    if parsed and isinstance(content, str):
                        by_url[profile_key(parsed[1])] = (
                            content[:8000]
                        )

                for candidate in candidates_web:
                    text = by_url.get(
                        profile_key(candidate.url),
                        "",
                    ).strip()

                    blocked_phrases = (
                        "login to continue",
                        "log in to continue",
                        "sign in to continue",
                        "page not found",
                        "not available right now",
                    )

                    if (
                        len(text) < 80
                        or any(
                            phrase in text[:350].casefold()
                            for phrase in blocked_phrases
                        )
                    ):
                        continue

                    results.append(
                        VerifiedCandidate(
                            candidate,
                            text,
                            "Tavily public extract",
                        )
                    )

                retrieved = sum(
                    1
                    for item in results
                    if item.method == "Tavily public extract"
                )

                statuses["Public profile extraction"] = (
                    "ok: extraction request completed; "
                    f"{retrieved} profiles yielded usable text; "
                    "identity unverified"
                )

        except (
            httpx.HTTPError,
            ValueError,
            TypeError,
            AttributeError,
        ):
            statuses["Public profile extraction"] = (
                "unavailable: network or invalid provider response"
            )

    elif candidates_web:
        statuses["Public profile extraction"] = (
            "not configured; unverified indexed profiles omitted"
        )

    # Preserve discovery order across providers before
    # the assessment limit is applied.
    positions = {
        profile_key(candidate.url): index
        for index, candidate in enumerate(candidates)
    }

    results.sort(
        key=lambda item: positions.get(
            profile_key(item.candidate.url),
            len(candidates),
        )
    )

    return results, statuses