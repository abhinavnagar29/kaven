"""Live web search (ADR 014).

Neither Anthropic's nor DeepSeek's plain chat API gives a model live internet access by
itself -- asking either to "search" without real results just produces a plausible-sounding
guess from its training data, which is exactly the hallucination this project refuses to ship
(ADR 011). Real research needs a real search call. Tavily is used here because it is built for
feeding LLMs (returns extracted page content, not raw HTML) and has a free tier.
"""
from __future__ import annotations

from dataclasses import dataclass

import httpx

from brain.providers.base import ModelProviderError

TIMEOUT_S = 30.0


class SearchError(ModelProviderError):
    """Raised for any failure calling the search provider."""


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    content: str


async def web_search(query: str, api_key: str, max_results: int = 5) -> list[SearchResult]:
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
            resp = await client.post(
                "https://api.tavily.com/search",
                json={"api_key": api_key, "query": query, "max_results": max_results, "search_depth": "basic"},
            )
            resp.raise_for_status()
            data = resp.json()
            return [
                SearchResult(title=r.get("title", ""), url=r["url"], content=r.get("content", ""))
                for r in data.get("results", [])
            ]
    except httpx.HTTPError as exc:
        raise SearchError(f"web search failed: {exc}") from exc
    except (KeyError, ValueError) as exc:
        raise SearchError(f"unexpected search response: {exc}") from exc
