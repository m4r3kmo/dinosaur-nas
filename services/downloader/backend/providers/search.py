from concurrent.futures import (
    ThreadPoolExecutor,
)

from .fastshare import FastShareProvider
from .webshare import WebShareProvider


def search_all(query, limit=100, providers=None):

    if providers is None:
        providers = [
            FastShareProvider(),
            WebShareProvider(),
        ]

    results = []
    sources = {}

    with ThreadPoolExecutor(
        max_workers=max(1, len(providers))
    ) as executor:

        futures = {
            executor.submit(
                provider.search,
                query,
                limit,
            ): provider.name
            for provider in providers
        }

        for future, name in futures.items():

            try:
                items = future.result()

                results.extend(
                    item.to_dict()
                    for item in items
                )

                sources[name] = {
                    "status": "ok",
                    "total": len(items),
                }

            except Exception:

                sources[name] = {
                    "status": "unavailable",
                    "total": 0,
                }

    return {
        "query": query,
        "total": len(results),
        "sources": sources,
        "results": results,
    }
