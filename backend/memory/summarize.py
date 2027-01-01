"""Extractive summaries that work offline. Every sentence is copied from the source, with its page."""

from __future__ import annotations

import re
from collections import Counter

from backend.memory.extract import Section
from backend.policies.injection import scan

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])|\n{2,}")


def sentences(sections: list[Section]) -> list[tuple[int | None, str]]:
    out = []
    for page, text in sections:
        for s in _SENTENCE.split(text):
            s = re.sub(r"\s+", " ", s).strip()
            if 30 <= len(s) <= 500:
                out.append((page, s))
    return out


def extractive(sections: list[Section], count: int = 5, focus: str = "") -> tuple[list[tuple[int | None, str]], int]:
    """Top sentences in reading order, and how many were dropped for looking like injected instructions."""
    from backend.tools.files import terms

    found = sentences(sections)
    candidates = [(p, s) for p, s in found if not scan(s)]
    dropped = len(found) - len(candidates)
    if not candidates:
        candidates = [(p, t.strip()[:400]) for p, t in sections if not scan(t)][:count]
        return candidates, dropped
    freq = Counter(w for _, s in candidates for w in set(terms(s)) if len(w) > 3)
    wanted = set(terms(focus)) if focus else set()

    def score(i: int) -> float:
        words = set(terms(candidates[i][1]))
        base = sum(freq[w] for w in words if len(w) > 3) / (len(words) + 5)
        return base * (1.25 if i < max(3, len(candidates) // 20) else 1) + 3 * len(words & wanted)

    chosen: list[int] = []
    for i in sorted(range(len(candidates)), key=lambda i: -score(i)):
        words = set(terms(candidates[i][1]))
        if all(len(words & set(terms(candidates[j][1]))) < 0.6 * max(1, len(words)) for j in chosen):
            chosen.append(i)
        if len(chosen) >= count:
            break
    return [candidates[i] for i in sorted(chosen)], dropped
