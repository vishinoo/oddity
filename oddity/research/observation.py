"""The Observation: one claim with a paper trail (CONCEPTS §10).

Agents must return these, not paragraphs. Confidence is assigned by RULE from the
source type, not by the AI's opinion, so it's consistent and auditable.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

SOURCE_CONFIDENCE = {
    "official": 0.95,     # league / team announcements, official injury reports
    "data": 0.85,         # stats sites, our own database
    "reporter": 0.75,     # named beat reporters / insiders
    "major_media": 0.70,  # ESPN, TSN, The Athletic, etc.
    "other": 0.50,
    "social": 0.35,       # Reddit, fan posts, unverified chatter
}
CATEGORIES = {"injury", "lineup", "news", "stat", "sentiment", "odds", "history", "schedule", "other"}
STANCES = {"favours_home", "favours_away", "neutral"}


@dataclass
class Observation:
    agent: str
    claim: str
    category: str = "other"
    entity: str | None = None
    stance: str = "neutral"
    source_type: str = "other"
    source_name: str | None = None
    url: str | None = None
    published_at: str | None = None
    confidence: float = 0.5

    def normalise(self) -> "Observation":
        self.category = self.category if self.category in CATEGORIES else "other"
        self.stance = self.stance if self.stance in STANCES else "neutral"
        self.source_type = self.source_type if self.source_type in SOURCE_CONFIDENCE else "other"
        self.confidence = SOURCE_CONFIDENCE[self.source_type]
        self.claim = self.claim.strip()[:600]
        return self

    def to_dict(self) -> dict:
        return asdict(self)


FIELDS = {"claim", "category", "entity", "stance", "source_type", "source_name", "url", "published_at"}


def parse_observations(agent: str, text: str) -> list[Observation]:
    """Pull the JSON list of observations out of an agent's reply.

    Agents are asked for a ```json block; we also accept bare JSON. Anything that
    doesn't parse is dropped rather than guessed at.
    """
    candidates = re.findall(r"```(?:json)?\s*(.*?)```", text, flags=re.S) or [text]
    for chunk in reversed(candidates):
        chunk = chunk.strip()
        start = min([i for i in (chunk.find("{"), chunk.find("[")) if i >= 0], default=-1)
        if start < 0:
            continue
        try:
            data = json.loads(chunk[start:])
        except json.JSONDecodeError:
            continue
        items = data.get("observations", []) if isinstance(data, dict) else data
        out = []
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict) and item.get("claim"):
                out.append(Observation(agent=agent, **{k: item.get(k) for k in FIELDS if item.get(k) is not None}).normalise())
        return out
    return []
