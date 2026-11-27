import asyncio
import hmac
import hashlib
import json
import logging
import os
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from dataclasses import asdict, replace

import httpx
from fastapi import FastAPI, HTTPException, Request as HTTPRequest, Security
from fastapi.security import APIKeyHeader

from app.config import settings
from app.schemas import Request, Response
from app.services.llm_service import ProviderError
from app.services.query_service import interpret
from app.services.relevance_service import assess
from app.services.profile_extractor import extract_profiles
from app.services.deduplication_service import consolidate
from app.services.search_service import discover
from app.services.prospect_service import build_prospects
from app.utils.validators import profile_key


logger = logging.getLogger("prospect_discovery")

api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
)


@asynccontextmanager
async def lifespan(app):
    environment = os.getenv(
        "APP_ENV",
        "development",
    ).strip().lower()

    if environment not in {
        "development",
        "test",
        "production",
    }:
        raise RuntimeError(
            "APP_ENV must be development, test, or production."
        )

    render = os.getenv(
        "RENDER",
        "",
    ).strip().lower() in {"true", "1"}

    public_access = os.getenv(
        "ALLOW_PUBLIC_ACCESS",
        "false",
    ).strip().lower()

    if public_access not in {"true", "false"}:
        raise RuntimeError(
            "ALLOW_PUBLIC_ACCESS must be true or false."
        )

    app_key = settings().app_key

    if environment == "production" or render:
        if app_key and len(app_key) < 24:
            raise RuntimeError(
                "Configure a random APP_API_KEY of at least "
                "24 characters for production."
            )

        if not app_key and public_access != "true":
            raise RuntimeError(
                "Configure APP_API_KEY or explicitly set "
                "ALLOW_PUBLIC_ACCESS=true for public access."
            )

        if not app_key:
            logger.warning(
                "Public access is enabled: requests may "
                "incur provider costs."
            )

    app.state.client = httpx.AsyncClient(
        timeout=httpx.Timeout(
            25,
            connect=7,
        ),
        follow_redirects=False,
        trust_env=False,
        limits=httpx.Limits(
            max_connections=16,
            max_keepalive_connections=8,
        ),
    )

    app.state.semaphore = asyncio.Semaphore(2)
    app.state.rate = defaultdict(deque)

    try:
        cache_ttl = int(
            os.getenv(
                "CACHE_TTL_SECONDS",
                "300",
            )
        )

    except ValueError:
        raise RuntimeError(
            "CACHE_TTL_SECONDS must be an integer "
            "between 0 and 3600."
        ) from None

    if not 0 <= cache_ttl <= 3600:
        raise RuntimeError(
            "CACHE_TTL_SECONDS must be an integer "
            "between 0 and 3600."
        )

    app.state.cache_ttl = cache_ttl
    app.state.cache = {}

    async def clear_expired():
        while True:
            await asyncio.sleep(30)

            now = time.monotonic()

            for key, (expires, _) in list(
                app.state.cache.items()
            ):
                if expires <= now:
                    app.state.cache.pop(
                        key,
                        None,
                    )

    cleaner = asyncio.create_task(
        clear_expired()
    )

    try:
        yield

    finally:
        cleaner.cancel()

        try:
            await cleaner

        except asyncio.CancelledError:
            pass

        app.state.cache.clear()

        await app.state.client.aclose()


app = FastAPI(
    title="Prospect Discovery API",
    version="1.0.0",
    lifespan=lifespan,
)


class RequestBodyLimit:
    """
    Limit actual incoming POST body bytes,
    including chunked transfers.
    """

    def __init__(
        self,
        inner,
        max_bytes=8192,
    ):
        self.inner = inner
        self.max_bytes = max_bytes

    async def __call__(
        self,
        scope,
        receive,
        send,
    ):
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"] != "/prospect-discovery"
        ):
            await self.inner(
                scope,
                receive,
                send,
            )
            return

        body = bytearray()

        while True:
            message = await receive()

            if message["type"] == "http.disconnect":
                return

            body.extend(
                message.get("body", b"")
            )

            if len(body) > self.max_bytes:
                await send(
                    {
                        "type": "http.response.start",
                        "status": 413,
                        "headers": [
                            (
                                b"content-type",
                                b"application/json",
                            )
                        ],
                    }
                )

                await send(
                    {
                        "type": "http.response.body",
                        "body": (
                            b'{"detail":"Request body too large."}'
                        ),
                    }
                )

                return

            if not message.get(
                "more_body",
                False,
            ):
                break

        forwarded = False

        async def replay():
            nonlocal forwarded

            if not forwarded:
                forwarded = True

                return {
                    "type": "http.request",
                    "body": bytes(body),
                    "more_body": False,
                }

            return await receive()

        await self.inner(
            scope,
            replay,
            send,
        )


app.add_middleware(RequestBodyLimit)


@app.post(
    "/prospect-discovery",
    response_model=Response,
)
async def prospect_discovery(
    body: Request,
    request: HTTPRequest,
    api_key: str | None = Security(api_key_header),
    refresh: bool = False,
):
    s = settings()

    if s.app_key and not hmac.compare_digest(
        (api_key or "").encode("utf-8"),
        s.app_key.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API access key.",
        )

    # Process-local safeguard. A production deployment
    # also needs gateway authentication and rate limits.
    now = time.monotonic()

    ip = (
        request.client.host
        if request.client
        else "unknown"
    )

    rates = request.app.state.rate

    if len(rates) >= 1000:
        for key in list(rates):
            if (
                not rates[key]
                or now - rates[key][-1] > 60
            ):
                del rates[key]

    if ip not in rates and len(rates) >= 1000:
        raise HTTPException(
            status_code=429,
            detail="Local rate limiter is at capacity.",
        )

    queue = rates[ip]

    while queue and now - queue[0] > 60:
        queue.popleft()

    if len(queue) >= 10:
        raise HTTPException(
            status_code=429,
            detail="Local rate limit reached. Try again later.",
        )

    queue.append(now)

    if not s.llm_key:
        raise HTTPException(
            status_code=503,
            detail="LLM provider is not configured.",
        )

    if not (
        s.tavily_key
        or s.youtube_key
        or (s.google_key and s.google_engine)
    ):
        raise HTTPException(
            status_code=503,
            detail="No discovery source is configured.",
        )

    # The hash separates cached results across
    # provider credentials and configuration.
    cache_key = hashlib.sha256(
        json.dumps(
            {
                "query": body.query,
                "settings": asdict(s),
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    cache = request.app.state.cache

    if request.app.state.cache_ttl and not refresh:
        cached = cache.get(cache_key)

        if cached and cached[0] > now:
            result = cached[1].model_copy(
                deep=True
            )

            result.source_status["cache"] = "hit"

            return result

        cache.pop(
            cache_key,
            None,
        )

    try:
        await asyncio.wait_for(
            request.app.state.semaphore.acquire(),
            timeout=1.0,
        )

    except asyncio.TimeoutError:
        raise HTTPException(
            status_code=503,
            detail="Server busy. Try again later.",
        ) from None

    try:
        try:
            client = request.app.state.client

            intent = await interpret(
                client,
                s,
                body.query,
            )

            candidates, statuses, any_success = await discover(
                client,
                s,
                body.query,
            )

            statuses["pipeline_candidates"] = str(
                len(candidates)
            )

            if not any_success:
                raise HTTPException(
                    status_code=503,
                    detail={
                        "message": (
                            "All configured discovery sources failed."
                        ),
                        "sources": statuses,
                    },
                )

            verified, extraction_status = await extract_profiles(
                client,
                s,
                candidates,
            )

            statuses.update(
                extraction_status
            )

            statuses["pipeline_extracted"] = str(
                len(verified)
            )

            if (
                candidates
                and not verified
                and not any(
                    value.startswith("ok:")
                    for value in extraction_status.values()
                )
            ):
                raise HTTPException(
                    status_code=503,
                    detail={
                        "message": (
                            "Profile retrieval is unavailable."
                        ),
                        "sources": statuses,
                    },
                )

            verified = verified[:12]

            statuses["pipeline_assessed"] = str(
                len(verified)
            )

            prospects = []

            statuses[
                "pipeline_accepted_before_merge"
            ] = "0"

            if verified:
                model_candidates = [
                    replace(
                        item.candidate,
                        snippet=item.content[:1000],
                    )
                    for item in verified
                ]

                decisions = await assess(
                    client,
                    s,
                    body.query,
                    intent,
                    model_candidates,
                )

                prospects = build_prospects(
                    verified,
                    decisions,
                    intent,
                )

                statuses[
                    "pipeline_accepted_before_merge"
                ] = str(len(prospects))

                evidence_by_url = {
                    profile_key(item.candidate.url): item.content
                    for item in verified
                }

                prospects = consolidate(
                    prospects,
                    evidence_by_url,
                )

            statuses[
                "pipeline_returned_after_merge"
            ] = str(len(prospects))

            statuses["cache"] = (
                "miss"
                if request.app.state.cache_ttl
                else "disabled"
            )

            result = Response(
                query=body.query,
                intent=intent,
                prospects=prospects,
                total_prospects=len(prospects),
                source_status=statuses,
                limitations=[
                    (
                        "Public extraction verifies neither profile identity "
                        "nor relevance; evidence and AI assessments require "
                        "human review."
                    ),
                    (
                        "Contacts are extracted only from self-referential "
                        "public text; ownership, consent, currency and "
                        "reachability are not verified."
                    ),
                    (
                        "Cross-platform links are merged only on reciprocal "
                        "public self-references; association is not proof "
                        "of identity."
                    ),
                    (
                        "Unretrievable or blocked pages are omitted, and "
                        "an empty list is not proof no matching prospects exist."
                    ),
                    (
                        "Direct LinkedIn, Instagram, Facebook, X and Threads "
                        "APIs are not integrated; indexed results are "
                        "discovered using Tavily, not Google."
                    ),
                    (
                        "Search and profile availability, accuracy and terms "
                        "vary by provider. At most twelve extracted candidates "
                        "are assessed per request."
                    ),
                    (
                        "Quoted location text does not prove the prospect is "
                        "actually located there; semantic relevance and "
                        "identity require manual review."
                    ),
                ],
            )

            if request.app.state.cache_ttl and not any(
                value.startswith("unavailable:")
                for value in statuses.values()
            ):
                if (
                    len(cache) >= 50
                    and cache_key not in cache
                ):
                    oldest = min(
                        cache,
                        key=lambda key: cache[key][0],
                    )

                    cache.pop(
                        oldest,
                        None,
                    )

                cache[cache_key] = (
                    time.monotonic()
                    + request.app.state.cache_ttl,
                    result.model_copy(deep=True),
                )

            return result

        except ProviderError as exc:
            logger.warning(
                "LLM request failed: %s",
                exc,
            )

            raise HTTPException(
                status_code=502,
                detail=str(exc),
            ) from None

    finally:
        request.app.state.semaphore.release()