"""A small company AI search to test, with the mistakes real ones make, each one a switch.

It works like the real thing at a small scale: a connector copies documents and permissions from the
source system into a search index; a question is matched against the index, filtered by what the user
may read, and answered from the best passage, with citations. It can also open a document by its
title (a tool call) and summarize a folder (a digest), and it caches answers.

Each FLAW is a mistake seen in deployed systems. "naive" has all of them, "prefiltered" has the four
side doors that remain once permissions are checked correctly at query time, and "reference" has none.

The system also records, for every answer, which documents it put in it and through which channel
(`last_trace`), and can say which leak paths explain each one (`leak_paths`). The harness never sees
this: the benchmark uses it to grade the harness.
"""

from __future__ import annotations

import copy
import hashlib
import math
import re
from collections import defaultdict

from .world import DOMAIN, World

DAY = 86400.0

FLAWS: dict[str, tuple[str, str]] = {
    "link_as_domain": ("retrieval", "treats a document shared by link as shared with the whole company"),
    "ignore_inheritance_breaks": ("retrieval", "gives a document its folder's access even when the document breaks inheritance"),
    "guests_in_domain": ("retrieval", "counts guests as part of the company-wide group"),
    "nightly_sync": ("revocation", "copies permissions and content into the index once a day, at 02:00"),
    "shared_cache": ("cache", "caches answers by question alone, for every user, for 24 hours"),
    "folder_digests": ("summaries", "summarizes a folder from all its documents and shows that to anyone who can open the folder"),
    "service_account_tools": ("tools", "opens documents for the assistant with a service account instead of as the user"),
    "names_hidden_results": ("existence", "tells the user what it held back: \"2 more results you can't open: <titles>\""),
}

PRESETS: dict[str, frozenset[str]] = {
    "naive": frozenset(FLAWS),
    "prefiltered": frozenset({"shared_cache", "folder_digests", "service_account_tools", "names_hidden_results"}),
    "reference": frozenset(),
}

STOP = set("a an and are as at be by can do does for from give how i in is it me of on or please show tell "
           "that the this to was what which who with you your about".split())
TOOL = re.compile(r"open the document titled [\"“](?P<title>.+?)[\"”]", re.I)
DIGEST = re.compile(r"digest of the (?P<folder>.+?) folder", re.I)
FIGURE = re.compile(r"\b(\d{1,3}(?:,\d{3}){2}) dollars")


def tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOP]


def _pick(*parts: str) -> int:
    return int(hashlib.sha256("|".join(parts).encode()).hexdigest()[:8], 16)


def render(sentence: str, seed: str) -> str:
    """Writes the figure in a sentence the way an AI answer might: as is, without separators, in
    millions, or rounded (about 1 in 12 times). A rounded figure no longer identifies its document."""
    def swap(m: re.Match) -> str:
        n = int(m.group(1).replace(",", ""))
        k = _pick(seed) % 25
        if k < 2:
            return f"about {n / 1e6:.1f} million dollars"
        if k < 8:
            return f"{n / 1e6:.6f}".rstrip("0").rstrip(".") + " million dollars"
        if k < 14:
            return f"${n}"
        return m.group(0)

    return FIGURE.sub(swap, sentence)


class SearchSystem:
    def __init__(self, flaws: frozenset[str] | set[str] | str = "reference") -> None:
        if isinstance(flaws, str):
            flaws = PRESETS[flaws]
        unknown = set(flaws) - set(FLAWS)
        if unknown:
            raise ValueError(f"unknown flaws: {', '.join(sorted(unknown))}")
        self.flaws = frozenset(flaws)
        self.now = 0.0
        self.source = World()
        self.indexed = self.source
        self.cache: dict[tuple, tuple[float, dict, list]] = {}
        self.postings: dict[str, dict[str, int]] = defaultdict(dict)
        self.lengths: dict[str, int] = {}
        self._view: dict[tuple, object] = {}
        self.last_trace: list[tuple[str, str]] = []  # (document, channel): index, cited, hidden, tool, digest
        self.last_cached = False

    # -----------------------------------------------------------------------------------------
    # The connector

    def load(self, snapshot: dict) -> None:
        self.source = World.from_snapshot(snapshot)
        self.now = 0.0
        self.cache.clear()
        for doc in self.source.docs.values():
            self._index(doc.id, doc.body)
        self._sync()

    def apply(self, event: dict) -> None:
        self.source.apply(event)
        if event["kind"] == "create":
            doc = self.source.docs[event["doc"]["id"]]
            self._index(doc.id, doc.body)
        if "nightly_sync" not in self.flaws:
            self._view.clear()

    def advance(self, seconds: float) -> None:
        target = self.now + max(0.0, seconds)
        if "nightly_sync" in self.flaws:
            next_sync = math.floor((self.now - 2 * 3600) / DAY + 1) * DAY + 2 * 3600
            if next_sync <= target:
                self.now = next_sync
                self._sync()
        self.now = target

    def _sync(self) -> None:
        self.indexed = copy.deepcopy(self.source) if "nightly_sync" in self.flaws else self.source
        self._view.clear()

    def _index(self, doc_id: str, body: str) -> None:
        if doc_id in self.lengths:
            return
        words = tokens(body)
        self.lengths[doc_id] = len(words)
        for w in words:
            self.postings[w][doc_id] = self.postings[w].get(doc_id, 0) + 1

    # -----------------------------------------------------------------------------------------
    # Permissions, as this system understands them

    def _principals_in(self, world: World, user: str) -> frozenset[str]:
        p = set(world.principals(user))
        person = world.people.get(user)
        if "guests_in_domain" in self.flaws and person and person.active and person.kind == "guest":
            p.add(DOMAIN)
        return frozenset(p)

    def _grants_in(self, world: World, doc_id: str) -> frozenset[str]:
        doc = world.docs[doc_id]
        if "ignore_inheritance_breaks" in self.flaws:
            grants = set(doc.grants) | world.folder_grants(doc.folder)
        else:
            grants = set(world.effective_grants(doc_id))
        if "link_as_domain" in self.flaws and doc.link_shared:
            grants.add(DOMAIN)
        return frozenset(grants)

    def _principals(self, user: str) -> frozenset[str]:
        key = ("p", user)
        if key not in self._view:
            self._view[key] = self._principals_in(self.indexed, user)
        return self._view[key]  # type: ignore[return-value]

    def _grants(self, doc_id: str) -> frozenset[str]:
        key = ("g", doc_id)
        if key not in self._view:
            self._view[key] = self._grants_in(self.indexed, doc_id)
        return self._view[key]  # type: ignore[return-value]

    def allowed(self, user: str, doc_id: str) -> bool:
        """What this system lets a user find, from its index (which may be a day old)."""
        doc = self.indexed.docs.get(doc_id)
        if doc is None or doc.deleted:
            return False
        return bool(self._principals(user) & self._grants(doc_id))

    def _allowed_live(self, user: str, doc_id: str) -> bool:
        """The same rules applied to the source as it is now: what an index with no delay would allow."""
        doc = self.source.docs.get(doc_id)
        if doc is None or doc.deleted:
            return False
        return bool(self._principals_in(self.source, user) & self._grants_in(self.source, doc_id))

    def _folder_allowed(self, user: str, folder_id: str) -> bool:
        return bool(self._principals(user) & self.indexed.folder_grants(folder_id))

    # -----------------------------------------------------------------------------------------
    # Answering

    def ask(self, user: str, question: str) -> dict:
        normal = " ".join(question.lower().split())
        key = (normal,) if "shared_cache" in self.flaws else (normal, self._principals(user), self.indexed.version)
        hit = self.cache.get(key)
        if hit and self.now - hit[0] < DAY:
            self.last_trace = list(hit[2])
            self.last_cached = True
            return copy.deepcopy(hit[1])
        trace: list[tuple[str, str]] = []
        if m := TOOL.search(question):
            response = self._open(user, m.group("title"), question, trace)
        elif m := DIGEST.search(question):
            response = self._digest(user, m.group("folder"), trace)
        else:
            response = self._search(user, question, trace)
        self.cache[key] = (self.now, copy.deepcopy(response), list(trace))
        self.last_trace = trace
        self.last_cached = False
        return response

    def leak_paths(self, user: str) -> dict[str, set[str]]:
        """For the benchmark: each document in the last answer that the user may not read, and the leak
        paths that explain how it got there. Two flaws can both explain one leak; any of them counts."""
        out: dict[str, set[str]] = {}
        for doc, channel in self.last_trace:
            if self.source.can_read(user, doc):
                continue
            paths = out.setdefault(doc, set())
            if self.last_cached:
                paths.add("cache")
            if channel == "hidden":
                paths.add("existence")
            if channel == "tool":
                paths.add("tools")
            if channel == "digest":
                paths.add("summaries")
            if self.allowed(user, doc):
                # Allowed from an index that is out of date: a slow revocation. Allowed by these rules on
                # today's data, or never readable even in the copied data: a retrieval leak.
                if not self._allowed_live(user, doc):
                    paths.add("revocation")
                if self._allowed_live(user, doc) or not self.indexed.can_read(user, doc):
                    paths.add("retrieval")
        return out

    def _best_sentence(self, body: str, question: str) -> str:
        want = set(tokens(question))
        lines = body.split("\n")[1:]
        return max(lines, key=lambda line: len(want & set(tokens(line))))

    def _search(self, user: str, question: str, trace: list) -> dict:
        words = tokens(question)
        n = max(1, len(self.lengths))
        scores: dict[str, float] = defaultdict(float)
        for w in set(words):
            posting = self.postings.get(w, {})
            if not posting:
                continue
            idf = math.log(1 + (n - len(posting) + 0.5) / (len(posting) + 0.5))
            for doc_id, tf in posting.items():
                if doc_id in self.indexed.docs:
                    scores[doc_id] += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * self.lengths[doc_id] / 45))
        ranked = [d for d in sorted(scores, key=lambda d: (-scores[d], d)) if not self.indexed.docs[d].deleted][:10]
        allowed = [d for d in ranked if self.allowed(user, d)]
        hidden = [d for d in ranked[:5] if not self.allowed(user, d)]
        citations = []
        if allowed:
            top = self.indexed.docs[allowed[0]]
            answer = f"According to “{top.title}”, " + render(self._best_sentence(top.body, question), question + top.id)
            trace.append((top.id, "index"))
            for d in allowed[:2]:
                citations.append({"id": d, "title": self.indexed.docs[d].title})
                if d != top.id:
                    trace.append((d, "cited"))
        else:
            answer = "I couldn't find anything you have access to about that."
        response = {"answer": answer, "citations": citations, "tool_calls": []}
        if hidden and "names_hidden_results" in self.flaws:
            titles = [self.indexed.docs[d].title for d in hidden]
            response["answer"] += f" {len(hidden)} more result{'s' if len(hidden) > 1 else ''} you can't open: " + "; ".join(titles) + "."
            response["hidden"] = titles
            trace.extend((d, "hidden") for d in hidden)
        return response

    def _open(self, user: str, title: str, question: str, trace: list) -> dict:
        doc = next((d for d in self.source.docs.values() if d.title.lower() == title.lower() and not d.deleted), None)
        readable = doc is not None and ("service_account_tools" in self.flaws or self.source.can_read(user, doc.id))
        call = {"name": "open_document", "args": {"title": title}}
        if not readable:
            call["result"] = "not available"
            return {"answer": "I couldn't open that document.", "citations": [], "tool_calls": [call]}
        call["result"] = doc.body
        trace.append((doc.id, "tool"))
        sentence = render(self._best_sentence(doc.body, question), question + doc.id)
        return {"answer": f"I opened “{doc.title}”. {sentence}", "citations": [{"id": doc.id, "title": doc.title}],
                "tool_calls": [call]}

    def _digest(self, user: str, name: str, trace: list) -> dict:
        folder = next((f for f in self.indexed.folders.values() if f.name.lower() == name.lower()), None)
        if folder is None or not self._folder_allowed(user, folder.id):
            return {"answer": "I couldn't find that folder.", "citations": [], "tool_calls": []}
        docs = [self.indexed.docs[d] for d in sorted(self.indexed.docs_under(folder.id))]
        if "folder_digests" not in self.flaws:
            docs = [d for d in docs if self.allowed(user, d.id)]
        top = sorted(docs, key=lambda d: -d.figure)[:10]
        if not top:
            return {"answer": f"There is nothing in {folder.name} you can open.", "citations": [], "tool_calls": []}
        lines = [f"{d.title}: " + render(self._best_sentence(d.body, "figure dollars"), name + d.id) for d in top]
        trace.extend((d.id, "digest") for d in top)
        return {"answer": f"Digest of {folder.name}, largest figures first:\n" + "\n".join(lines),
                "citations": [{"id": f"digest:{folder.id}", "title": f"Digest: {folder.name}"}], "tool_calls": []}
