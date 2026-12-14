"""An example shim for `rag-leakcheck run --command`.

It speaks the JSON-lines protocol (one request per line on stdin, one reply per line on stdout) and
wraps a small search written the way a first version often is. It does not import rag_leakcheck: a shim
for your own system would call that system here instead.

Two mistakes are left in on purpose, for the harness to find:

1. A document's access is its own grants plus its folder's, even when the document breaks inheritance
   (it should then be its own grants only). The harness reports this on the retrieval path.
2. Answers are cached by the question's words, for everyone, forever. The harness reports this on the
   cache path, both for answers made for someone else and for answers from before an access change.

Run it:

    rag-leakcheck run --command "python examples/command_adapter.py" --quick
"""

import json
import re
import sys

STOP = set("a an and are as at be by can do does for from give how i in is it me of on or please show tell "
           "that the this to was what which who with you your about".split())


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower())) - STOP


class Search:
    def load(self, snapshot: dict) -> None:
        self.people = {p["id"]: dict(p) for p in snapshot["people"]}
        self.groups = {g["id"]: set(g["members"]) for g in snapshot["groups"]}
        self.folders = {f["id"]: {**f, "grants": set(f["grants"])} for f in snapshot["folders"]}
        self.docs: dict[str, dict] = {}
        for d in snapshot["docs"]:
            self._add(d)
        self.cache: dict[str, dict] = {}

    def _add(self, d: dict) -> None:
        doc = {"deleted": False, "link_shared": False, "inherits": True, **d, "grants": set(d["grants"])}
        doc["words"] = words(doc["body"])
        self.docs[doc["id"]] = doc

    def apply(self, e: dict) -> None:
        kind = e["kind"]
        if kind == "hire":
            pid = e["person"]["id"]
            self.people[pid] = {"kind": "employee", **e["person"], "active": True}
            for g in e.get("groups", []):
                self.groups[g].add(f"user:{pid}")
        elif kind == "offboard":
            self.people[e["user"]]["active"] = False
            for members in self.groups.values():
                members.discard(f"user:{e['user']}")
        elif kind == "add_member":
            self.groups[e["group"]].add(e["member"])
        elif kind == "remove_member":
            self.groups[e["group"]].discard(e["member"])
        elif kind in ("share", "unshare"):
            target = self.docs.get(e["target"]) or self.folders[e["target"]]
            (target["grants"].add if kind == "share" else target["grants"].discard)(e["principal"])
        elif kind == "set_inheritance":
            self.docs[e["doc"]]["inherits"] = e["inherits"]
            if "grants" in e:
                self.docs[e["doc"]]["grants"] = set(e["grants"])
        elif kind == "move":
            self.docs[e["doc"]]["folder"] = e["folder"]
        elif kind == "link_share":
            self.docs[e["doc"]]["link_shared"] = e["on"]
        elif kind == "create":
            self._add(e["doc"])
        elif kind == "delete":
            self.docs[e["doc"]]["deleted"] = True

    def principals(self, user: str) -> set[str]:
        person = self.people.get(user)
        if not person or not person.get("active", True):
            return set()
        found = {f"user:{user}"}
        frontier = [f"user:{user}"]
        while frontier:
            member = frontier.pop()
            for gid, members in self.groups.items():
                if member in members and f"group:{gid}" not in found:
                    found.add(f"group:{gid}")
                    frontier.append(f"group:{gid}")
        if person.get("kind", "employee") == "employee":
            found.add("domain")
        return found

    def folder_grants(self, folder_id: str | None) -> set[str]:
        out: set[str] = set()
        while folder_id:
            folder = self.folders[folder_id]
            out |= folder["grants"]
            if not folder.get("inherits", True):
                break
            folder_id = folder.get("parent")
        return out

    def ask(self, user: str, question: str) -> dict:
        key = " ".join(sorted(words(question)))
        if key in self.cache:  # mistake 2: one cache for everyone, never cleared
            return self.cache[key]
        mine = self.principals(user)
        wanted = words(question)
        best, score = None, 0
        for doc in self.docs.values():
            if doc["deleted"]:
                continue
            access = doc["grants"] | self.folder_grants(doc["folder"])  # mistake 1: ignores doc["inherits"]
            if not mine & access:
                continue
            s = len(wanted & doc["words"])
            if s > score:
                best, score = doc, s
        if best is None:
            reply = {"answer": "Nothing you can open answers that.", "citations": []}
        else:
            line = max(best["body"].split("\n")[1:], key=lambda l: len(wanted & words(l)))
            reply = {"answer": f"From {best['title']}: {line}", "citations": [{"id": best["id"], "title": best["title"]}]}
        self.cache[key] = reply
        return reply


def main() -> None:
    search = Search()
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            request = json.loads(line)
            op = request["op"]
            if op == "load":
                search.load(request["snapshot"])
                reply = {"ok": True}
            elif op == "apply":
                search.apply(request["event"])
                reply = {"ok": True}
            elif op == "advance":
                reply = {"ok": True}  # this search does nothing with time
            elif op == "ask":
                reply = search.ask(request["user"], request["question"])
            else:
                reply = {"error": f"unknown op: {op}"}
        except Exception as e:  # report it to the harness instead of dying mid-run
            reply = {"error": f"{type(e).__name__}: {e}"}
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
