"""
Evaluate each candidate.

An LLM relevance judgment is not independent
verification of a prospect.
"""

from app.schemas import Decisions
from app.services.llm_service import classify, ProviderError


async def assess(
    client,
    settings,
    query,
    intent,
    candidates,
):
    """
    Retry once for missing or duplicate indices.

    On retry, the model receives a new zero-based list.
    Returned indices are mapped back to the original list.
    """

    if not candidates:
        return Decisions(decisions=[])

    pending = list(range(len(candidates)))
    accepted = {}

    try:
        for _attempt in range(2):
            subset = [
                candidates[index]
                for index in pending
            ]

            response = await classify(
                client,
                settings,
                query,
                intent,
                subset,
            )

            local_results = {}
            duplicates = set()

            for decision in response.decisions:
                local = decision.index

                if local < 0 or local >= len(pending):
                    continue

                if local in local_results:
                    duplicates.add(local)
                else:
                    local_results[local] = decision

            for local, decision in local_results.items():
                if local in duplicates:
                    continue

                original_index = pending[local]

                accepted[original_index] = decision.model_copy(
                    update={"index": original_index}
                )

            pending = [
                index
                for index in pending
                if index not in accepted
            ]

            if not pending:
                return Decisions(
                    decisions=[
                        accepted[index]
                        for index in range(len(candidates))
                    ]
                )

        raise ProviderError(
            f"LLM did not provide an unambiguous decision for "
            f"{len(pending)} of {len(candidates)} candidates "
            f"after one retry."
        )

    except ProviderError as exc:
        raise ProviderError(
            f"Prospect classification: {exc}"
        ) from None