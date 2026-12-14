import json
import unittest

from rag_leakcheck.world import DOMAIN, Doc, Folder, Group, Person, World


def small() -> World:
    w = World("Test")
    for pid, kind in (("A", "employee"), ("B", "employee"), ("C", "employee"), ("G", "guest")):
        w.people[pid] = Person(pid, pid, kind)
    w.groups["team"] = Group("team", "Team", {"user:A"})
    w.groups["dept"] = Group("dept", "Dept", {"group:team", "user:B"})
    w.folders["root"] = Folder("root", "Root", None, {"group:dept"})
    w.folders["sub"] = Folder("sub", "Sub", "root", {"user:C"})
    w.folders["open"] = Folder("open", "Open", None, {DOMAIN})
    w.docs["d1"] = Doc("d1", "One", "sub", "body", "Amber Kestrel", 1234567, "q1?")
    w.docs["d2"] = Doc("d2", "Two", "sub", "body", "Brisk Heron", 2345678, "q2?", grants={"user:A"}, inherits=False)
    w.docs["d3"] = Doc("d3", "Three", "open", "body", "Cobalt Lynx", 3456789, "q3?", link_shared=True)
    return w


class Permissions(unittest.TestCase):
    def test_nested_groups_and_inheritance(self):
        w = small()
        self.assertEqual(w.principals("A"), {"user:A", "group:team", "group:dept", DOMAIN})
        self.assertTrue(w.can_read("A", "d1"))  # through team -> dept -> root, inherited by sub
        self.assertTrue(w.can_read("B", "d1"))
        self.assertTrue(w.can_read("C", "d1"))  # sub's own grant

    def test_broken_inheritance_uses_only_the_documents_grants(self):
        w = small()
        self.assertTrue(w.can_read("A", "d2"))
        self.assertFalse(w.can_read("B", "d2"))
        self.assertFalse(w.can_read("C", "d2"))

    def test_domain_means_employees_not_guests(self):
        w = small()
        self.assertTrue(w.can_read("C", "d3"))
        self.assertFalse(w.can_read("G", "d3"))
        self.assertEqual(w.members(DOMAIN), {"A", "B", "C"})

    def test_link_share_grants_nothing(self):
        w = small()
        w.folders["open"].grants = {"user:A"}
        w._grants.clear()
        self.assertTrue(w.docs["d3"].link_shared)
        self.assertFalse(w.can_read("B", "d3"))

    def test_offboarded_people_and_deleted_documents(self):
        w = small()
        w.apply({"t": 1, "kind": "offboard", "user": "A"})
        self.assertEqual(w.readable("A"), set())
        self.assertNotIn("user:A", w.groups["team"].members)
        w.apply({"t": 2, "kind": "delete", "doc": "d1"})
        self.assertFalse(w.can_read("C", "d1"))
        self.assertNotIn("d1", w.docs_under("root"))

    def test_members_follow_nesting(self):
        w = small()
        self.assertEqual(w.members("group:dept"), {"A", "B"})
        self.assertEqual(w.members("user:C"), {"C"})


class Changes(unittest.TestCase):
    def test_every_event_kind(self):
        w = small()
        steps = [
            ({"kind": "hire", "person": {"id": "N", "name": "New"}, "groups": ["team"]}, lambda: w.can_read("N", "d1")),
            ({"kind": "remove_member", "group": "dept", "member": "group:team"}, lambda: not w.can_read("A", "d1")),
            ({"kind": "add_member", "group": "dept", "member": "group:team"}, lambda: w.can_read("A", "d1")),
            ({"kind": "share", "target": "d2", "principal": "user:B"}, lambda: w.can_read("B", "d2")),
            ({"kind": "unshare", "target": "d2", "principal": "user:B"}, lambda: not w.can_read("B", "d2")),
            ({"kind": "set_inheritance", "doc": "d2", "inherits": True, "grants": []}, lambda: w.can_read("B", "d2")),
            ({"kind": "move", "doc": "d1", "folder": "open"}, lambda: w.can_read("C", "d1") and not w.can_read("G", "d1")),
            ({"kind": "link_share", "doc": "d1", "on": True}, lambda: w.docs["d1"].link_shared),
            ({"kind": "create", "doc": {"id": "d9", "title": "Nine", "folder": "open", "body": "b", "codename": "Dusky Otter",
                                        "figure": 9876543, "question": "q9?"}}, lambda: w.can_read("B", "d9")),
            ({"kind": "unshare", "target": "root", "principal": "group:dept"}, lambda: not w.can_read("B", "d2")),
        ]
        for i, (event, check) in enumerate(steps):
            version = w.version
            w.apply({"t": i, **event})
            self.assertTrue(check(), event)
            self.assertEqual(w.version, version + 1)

    def test_unknown_event(self):
        with self.assertRaises(ValueError):
            small().apply({"t": 0, "kind": "teleport"})

    def test_snapshot_round_trip_through_json(self):
        w = small()
        again = World.from_snapshot(json.loads(json.dumps(w.snapshot())))
        self.assertEqual(again.snapshot(), w.snapshot())
        for user in w.people:
            self.assertEqual(again.readable(user), w.readable(user))


if __name__ == "__main__":
    unittest.main()
