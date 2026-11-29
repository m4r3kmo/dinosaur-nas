from fastshare import FastShareClient

from .base import SearchResult


class FastShareProvider:

    name = "fastshare"

    def search(self, query, limit=100):

        client = FastShareClient()
        results = client.search(
            query,
            pagination=limit,
        )

        return [
            SearchResult(
                provider=self.name,
                id=str(item["id"]),
                filename=item["filename"],
                size=int(
                    item.get("data", {}).get("value") or 0
                ),
                resolution=item.get("resolution"),
                duration=item.get("duration_f"),
                thumbnail=item.get("thumbnail"),
            )
            for item in results
            if item.get("id") and item.get("filename")
        ]
