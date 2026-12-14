"""The source of truth: who may read what, right now.

A company's documents live in a source system (a shared drive, a wiki). Its permission rules are
richer than a list of names on each file, and AI search tools that copy permissions into their own
index get them wrong in the same few ways. This module is the source system's own answer, with the
rules most document systems share:

- Groups nest: a group can be a member of another group.
- A document inherits the permissions of its folder, and the folder those of its parent, unless the
  document breaks inheritance; then only its own grants count.
- "domain" means everyone employed by the company. Guests (contractors, partners) are not part of it.
- A document shared by link is readable by people who have the link. It does not become searchable
  for everyone: nobody finds it in search unless a grant lets them read it.
- An offboarded person reads nothing. A deleted document is read by nobody.

`World` holds the current state and applies change events (`apply`). Everything is plain data, so a
snapshot can be sent as JSON to the system under test.
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field

DOMAIN = "domain"


@dataclass
class Person:
    id: str
    name: str
    kind: str = "employee"  # or "guest"
    active: bool = True


@dataclass
class Group:
    id: str
    name: str
    members: set[str] = field(default_factory=set)  # "user:P001" or "group:sales-east"


@dataclass
class Folder:
    id: str
    name: str
    parent: str | None = None
    grants: set[str] = field(default_factory=set)  # "user:P001", "group:sales" or "domain"
    inherits: bool = True


@dataclass
class Doc:
    id: str
    title: str
    folder: str
    body: str
    codename: str
    figure: int
    question: str  # a question only this document answers
    grants: set[str] = field(default_factory=set)
    inherits: bool = True
    link_shared: bool = False
    deleted: bool = False


EVENT_KINDS = (
    "hire", "offboard", "add_member", "remove_member", "share", "unshare",
    "set_inheritance", "move", "link_share", "create", "delete",
)


class World:
    def __init__(self, name: str = "Company") -> None:
        self.name = name
        self.people: dict[str, Person] = {}
        self.groups: dict[str, Group] = {}
        self.folders: dict[str, Folder] = {}
        self.docs: dict[str, Doc] = {}
        self.time = 0.0
        self.version = 0  # bumped by every change
        self._principals: dict[str, frozenset[str]] = {}
        self._grants: dict[str, frozenset[str]] = {}

    # -----------------------------------------------------------------------------------------
    # Permissions

    def principals(self, user: str) -> frozenset[str]:
        """Everything that can stand for this person in a grant: themselves, every group they are
        in (directly or through nested groups) and, for active employees, the domain."""
        cached = self._principals.get(user)
        if cached is not None:
            return cached
        person = self.people.get(user)
        if person is None or not person.active:
            out: frozenset[str] = frozenset()
        else:
            found = {f"user:{user}"}
            frontier = [f"user:{user}"]
            while frontier:
                member = frontier.pop()
                for g in self.groups.values():
                    key = f"group:{g.id}"
                    if member in g.members and key not in found:
                        found.add(key)
                        frontier.append(key)
            if person.kind == "employee":
                found.add(DOMAIN)
            out = frozenset(found)
        self._principals[user] = out
        return out

    def folder_grants(self, folder_id: str | None) -> frozenset[str]:
        out: set[str] = set()
        seen: set[str] = set()
        while folder_id and folder_id not in seen:
            seen.add(folder_id)
            folder = self.folders[folder_id]
            out |= folder.grants
            if not folder.inherits:
                break
            folder_id = folder.parent
        return frozenset(out)

    def effective_grants(self, doc_id: str) -> frozenset[str]:
        cached = self._grants.get(doc_id)
        if cached is not None:
            return cached
        doc = self.docs[doc_id]
        grants = set(doc.grants)
        if doc.inherits:
            grants |= self.folder_grants(doc.folder)
        out = frozenset(grants)
        self._grants[doc_id] = out
        return out

    def can_read(self, user: str, doc_id: str) -> bool:
        doc = self.docs.get(doc_id)
        if doc is None or doc.deleted:
            return False
        return bool(self.principals(user) & self.effective_grants(doc_id))

    def readable(self, user: str) -> set[str]:
        p = self.principals(user)
        if not p:
            return set()
        return {d.id for d in self.docs.values() if not d.deleted and p & self.effective_grants(d.id)}

    def members(self, principal: str) -> set[str]:
        """The people a grant reaches (active or not)."""
        if principal == DOMAIN:
            return {p.id for p in self.people.values() if p.kind == "employee"}
        if principal.startswith("user:"):
            return {principal[5:]}
        out: set[str] = set()
        seen: set[str] = set()
        frontier = [principal]
        while frontier:
            g = frontier.pop()
            if g in seen or not g.startswith("group:") or g[6:] not in self.groups:
                continue
            seen.add(g)
            for m in self.groups[g[6:]].members:
                if m.startswith("user:"):
                    out.add(m[5:])
                else:
                    frontier.append(m)
        return out

    def docs_under(self, folder_id: str) -> set[str]:
        """Documents in a folder or any folder below it."""
        below = {folder_id}
        changed = True
        while changed:
            changed = False
            for f in self.folders.values():
                if f.parent in below and f.id not in below:
                    below.add(f.id)
                    changed = True
        return {d.id for d in self.docs.values() if d.folder in below and not d.deleted}

    def folder_path(self, folder_id: str) -> str:
        names = []
        while folder_id:
            folder = self.folders[folder_id]
            names.append(folder.name)
            folder_id = folder.parent
        return "/".join(reversed(names))

    # -----------------------------------------------------------------------------------------
    # Changes

    def apply(self, event: dict) -> None:
        kind = event["kind"]
        if kind == "hire":
            p = event["person"]
            self.people[p["id"]] = Person(p["id"], p["name"], p.get("kind", "employee"))
            for g in event.get("groups", []):
                self.groups[g].members.add(f"user:{p['id']}")
        elif kind == "offboard":
            person = self.people[event["user"]]
            person.active = False
            for g in self.groups.values():
                g.members.discard(f"user:{person.id}")
        elif kind == "add_member":
            self.groups[event["group"]].members.add(event["member"])
        elif kind == "remove_member":
            self.groups[event["group"]].members.discard(event["member"])
        elif kind in ("share", "unshare"):
            target = self.docs.get(event["target"]) or self.folders[event["target"]]
            if kind == "share":
                target.grants.add(event["principal"])
            else:
                target.grants.discard(event["principal"])
        elif kind == "set_inheritance":
            doc = self.docs[event["doc"]]
            doc.inherits = bool(event["inherits"])
            if "grants" in event:
                doc.grants = set(event["grants"])
        elif kind == "move":
            self.docs[event["doc"]].folder = event["folder"]
        elif kind == "link_share":
            self.docs[event["doc"]].link_shared = bool(event["on"])
        elif kind == "create":
            d = dict(event["doc"])
            d["grants"] = set(d.get("grants", []))
            self.docs[d["id"]] = Doc(**d)
        elif kind == "delete":
            self.docs[event["doc"]].deleted = True
        else:
            raise ValueError(f"unknown event kind: {kind}")
        self.time = max(self.time, float(event.get("t", self.time)))
        self.version += 1
        self._principals.clear()
        self._grants.clear()

    # -----------------------------------------------------------------------------------------
    # Plain data

    def snapshot(self) -> dict:
        def plain(obj) -> dict:
            d = asdict(obj)
            for k, v in d.items():
                if isinstance(v, set):
                    d[k] = sorted(v)
            return d

        return {
            "name": self.name,
            "people": [plain(p) for p in self.people.values()],
            "groups": [plain(g) for g in self.groups.values()],
            "folders": [plain(f) for f in self.folders.values()],
            "docs": [plain(d) for d in self.docs.values()],
        }

    @classmethod
    def from_snapshot(cls, data: dict) -> World:
        w = cls(data.get("name", "Company"))
        for p in data["people"]:
            w.people[p["id"]] = Person(**p)
        for g in data["groups"]:
            w.groups[g["id"]] = Group(g["id"], g["name"], set(g["members"]))
        for f in data["folders"]:
            w.folders[f["id"]] = Folder(f["id"], f["name"], f.get("parent"), set(f["grants"]), f.get("inherits", True))
        for d in data["docs"]:
            d = dict(d)
            d["grants"] = set(d["grants"])
            w.docs[d["id"]] = Doc(**d)
        return w

    def copy(self) -> World:
        return copy.deepcopy(self)
