from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class SearchResult:
    provider: str
    id: str
    filename: str
    size: int
    resolution: str | None = None
    duration: str | None = None
    thumbnail: str | None = None
    password_protected: bool = False

    def to_dict(self):
        return asdict(self)
