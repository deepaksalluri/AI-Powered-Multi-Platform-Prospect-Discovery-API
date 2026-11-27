"""
Query understanding through a provider-backed,
schema-validated LLM.
"""

from app.services.llm_service import (
    understand,
    ProviderError,
)


async def interpret(
    client,
    settings,
    query,
):
    try:
        return await understand(
            client,
            settings,
            query,
        )

    except ProviderError as exc:
        raise ProviderError(
            f"Query understanding: {exc}"
        ) from None