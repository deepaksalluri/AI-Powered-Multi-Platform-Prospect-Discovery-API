import asyncio
from dataclasses import dataclass

import httpx

from app.config import Settings
from app.utils.validators import profile_url, profile_key

from app.platforms import (
    linkedin,
    instagram,
    facebook,
    x_platform,
    threads,
    youtube,
    google,
)


@dataclass(frozen=True)
class Candidate:
    platform: str
    url: str
    title: str
    snippet: str
    source: str


DOMAIN_GROUPS = {
    module.LABEL: module.DOMAINS
    for module in (
        linkedin,
        instagram,
        facebook,
        x_platform,
        threads,
        youtube,
    )
}


async def tavily_group(
    client,
    s,
    query,
    label,
    domains,
):
    try:
        response = await client.post(
            "https://api.tavily.com/search",
            headers={
                "Authorization": "Bearer " + s.tavily_key,
            },
            json={
                "query": query,
                "search_depth": "basic",
                "max_results": 5,
                "include_domains": domains,
                "include_answer": False,
                "include_raw_content": False,
                "auto_parameters": False,
            },
        )

        if response.status_code != 200:
            return [], (
                f"unavailable: HTTP {response.status_code}"
            )

        body = response.json()
        found = []

        for item in body.get("results", [])[:5]:
            parsed = profile_url(
                item.get("url", "")
            )

            if not parsed:
                continue

            if (
                label != "YouTube indexed"
                and parsed[0] != label
            ):
                continue

            if (
                label == "YouTube indexed"
                and parsed[0] != "YouTube"
            ):
                continue

            if (
                not isinstance(item.get("title"), str)
                or not isinstance(item.get("content"), str)
            ):
                continue

            found.append(
                Candidate(
                    *parsed,
                    item["title"][:300],
                    item["content"][:1000],
                    "Tavily",
                )
            )

        return (
            found,
            "ok: indexed results; not independently verified",
        )

    except (
        httpx.HTTPError,
        ValueError,
        TypeError,
        AttributeError,
    ):
        return (
            [],
            "unavailable: network or invalid provider response",
        )


async def youtube_search(client, s, query):
    return await youtube.youtube_search(
        client,
        s,
        query,
    )


async def google_search(client, s, query):
    return await google.google_search(
        client,
        s,
        query,
    )


async def discover(
    client,
    s: Settings,
    query: str,
):
    tasks = []
    statuses = {}

    if s.tavily_key:
        tasks.extend(
            (
                f"Tavily {module.LABEL}",
                module.search_index(client, s, query),
            )
            for module in (
                linkedin,
                instagram,
                facebook,
                x_platform,
                threads,
                youtube,
            )
        )
    else:
        statuses["Tavily"] = "not configured"

    if s.youtube_key:
        tasks.append(
            (
                "YouTube API",
                youtube_search(client, s, query),
            )
        )
    else:
        statuses["YouTube API"] = "not configured"

    if s.google_key and s.google_engine:
        tasks.append(
            (
                "Google Custom Search",
                google_search(client, s, query),
            )
        )
    else:
        statuses["Google Custom Search"] = (
            "not configured "
            "(existing eligible customers only)"
        )

    if not tasks:
        return [], statuses, False

    results = await asyncio.gather(
        *(coroutine for _, coroutine in tasks)
    )

    lanes = []
    any_success = False

    for (
        (label, _),
        (candidates, status),
    ) in zip(tasks, results):
        statuses[label] = status
        any_success |= status.startswith("ok:")
        lanes.append(candidates)

    preferred = {}

    for lane in lanes:
        for candidate in lane:
            key = profile_key(candidate.url)

            if not key:
                continue

            previous = preferred.get(key)

            if (
                previous is None
                or (
                    candidate.source == "YouTube API"
                    and previous.source != "YouTube API"
                )
            ):
                preferred[key] = candidate

    ordered = []
    seen = set()

    largest_lane = max(
        (len(lane) for lane in lanes),
        default=0,
    )

    for index in range(largest_lane):
        for lane in lanes:
            if index >= len(lane):
                continue

            candidate = lane[index]
            key = profile_key(candidate.url)

            if (
                not key
                or key in seen
                or preferred.get(key) is not candidate
            ):
                continue

            seen.add(key)
            ordered.append(candidate)

            if len(ordered) == 30:
                return ordered, statuses, any_success

    return ordered, statuses, any_success