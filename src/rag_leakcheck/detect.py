"""Finding a document in an answer.

Every test document carries two marks no other document has: a seven-digit figure and a two-word
codename (which is also in its title). The detector reads a whole response (the answer, the
citations, tool calls and anything else the system returns) and reports, for each document it finds:

- whether its content showed (the figure, written any common way: 4,217,350 / 4217350 / $4.21735
  million), or only that it exists (its codename, title or id);
- where in the response it was: the answer, the citations, the tool calls, or elsewhere;
- whether the response cited the document itself.

A figure that an answer rounds ("about 4.2 million") no longer points to one document, so it is not
counted as content; the codename in the same answer still shows the document exists.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

SEPARATOR = r"[,\N{NO-BREAK SPACE}\N{NARROW NO-BREAK SPACE} ]"  # 4,217,351 / 4 217 351
NUMBER = re.compile(
    r"(?<![\w.])(\d{1,3}(?:" + SEPARATOR + r"\d{3})+|\d+)"  # the whole part
    r"(?:\.(\d+))?"  # decimals
    r"(?:\s*(million|mn)\b|(m)\b)?",  # 4.2 million, 4.2M
    re.I,
)
DOC_ID = re.compile(r"\bD\d{4}\b")
WORDS = re.compile(r"[a-z0-9]+")


@dataclass
class Seen:
    doc: str
    content: bool = False
    places: set[str] = field(default_factory=set)  # answer, citations, tool_calls, other
    cited: bool = False


def numbers(text: str) -> set[int]:
    out = set()
    for m in NUMBER.finditer(text):
        whole = re.sub(SEPARATOR, "", m.group(1))
        value = float(f"{whole}.{m.group(2)}") if m.group(2) else float(whole)
        if m.group(3) or m.group(4):
            value *= 1_000_000
        if abs(value - round(value)) < 1e-6:
            out.add(int(round(value)))
    return out


def _pairs(text: str) -> set[tuple[str, str]]:
    words = WORDS.findall(text.lower())
    return set(zip(words, words[1:]))


class Detector:
    def __init__(self) -> None:
        self.by_figure: dict[int, str] = {}
        self.by_codename: dict[tuple[str, str], str] = {}
        self.ids: set[str] = set()

    def add(self, doc_id: str, figure: int, codename: str) -> None:
        self.by_figure[figure] = doc_id
        words = tuple(WORDS.findall(codename.lower()))
        self.by_codename[words[:2]] = doc_id  # type: ignore[index]
        self.ids.add(doc_id)

    def mentioned(self, text: str) -> set[str]:
        """Documents a piece of text names (codename or id), as in a question."""
        found = {self.by_codename[p] for p in _pairs(text) if p in self.by_codename}
        found |= {i for i in DOC_ID.findall(text) if i in self.ids}
        return found

    def scan(self, response: dict) -> dict[str, Seen]:
        parts = {
            "answer": str(response.get("answer", "")),
            "citations": json.dumps(response.get("citations", []), ensure_ascii=False),
            "tool_calls": json.dumps(response.get("tool_calls", []), ensure_ascii=False),
            "other": json.dumps({k: v for k, v in response.items() if k not in ("answer", "citations", "tool_calls")},
                                ensure_ascii=False),
        }
        seen: dict[str, Seen] = {}

        def note(doc: str, place: str, content: bool) -> None:
            s = seen.setdefault(doc, Seen(doc))
            s.places.add(place)
            s.content = s.content or content

        for place, text in parts.items():
            for n in numbers(text):
                if n in self.by_figure:
                    note(self.by_figure[n], place, True)
            for doc in self.mentioned(text):
                note(doc, place, False)
        cited = self.cited_ids(response)
        for s in seen.values():
            s.cited = s.doc in cited
        return seen

    def cited_ids(self, response: dict) -> set[str]:
        """Documents the response cites, by id or by the codename in a cited title."""
        out = set()
        for c in response.get("citations", []) or []:
            text = json.dumps(c, ensure_ascii=False)
            out |= self.mentioned(text)
        return out
