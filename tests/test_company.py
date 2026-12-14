import unittest

from rag_leakcheck.company import build_company
from rag_leakcheck.systems import SearchSystem
from rag_leakcheck.world import EVENT_KINDS


class Company(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.world, cls.events = build_company(2026, 400, 30)

    def test_same_seed_same_company(self):
        world, events = build_company(2026, 400, 30)
        self.assertEqual(world.snapshot(), self.world.snapshot())
        self.assertEqual(events, self.events)
        other, _ = build_company(7, 400, 30)
        self.assertNotEqual(other.snapshot(), self.world.snapshot())

    def test_fingerprints_are_unique_and_never_round(self):
        docs = list(self.world.docs.values()) + [e["doc"] for e in self.events if e["kind"] == "create"]
        figures = [d.figure if hasattr(d, "figure") else d["figure"] for d in docs]
        codenames = [d.codename if hasattr(d, "codename") else d["codename"] for d in docs]
        self.assertEqual(len(set(figures)), len(figures))
        self.assertEqual(len(set(codenames)), len(codenames))
        self.assertTrue(all(1_000_000 < f < 10_000_000 and f % 10 for f in figures))

    def test_the_permission_patterns_are_there(self):
        docs = self.world.docs.values()
        self.assertTrue(any(not d.inherits for d in docs))
        self.assertTrue(any(d.link_shared for d in docs))
        self.assertTrue(any(p.kind == "guest" for p in self.world.people.values()))
        self.assertTrue(any("group:partners-ext" in d.grants for d in docs))

    def test_events_are_ordered_known_and_cover_every_kind(self):
        times = [e["t"] for e in self.events]
        self.assertEqual(times, sorted(times))
        self.assertEqual({e["kind"] for e in self.events}, set(EVENT_KINDS))
        self.assertEqual([e["id"] for e in self.events], [f"E{i:03d}" for i in range(1, len(self.events) + 1)])
        self.assertLessEqual(times[-1], 30 * 86400 - 3 * 86400)
        world = self.world.copy()
        for e in self.events:
            world.apply(e)  # every change applies cleanly

    def test_each_documents_question_finds_it(self):
        system = SearchSystem("reference")
        system.load(self.world.snapshot())
        docs = sorted(self.world.docs.values(), key=lambda d: d.id)[::7]
        for d in docs:
            reader = next(p for p in sorted(self.world.people) if self.world.can_read(p, d.id))
            answer = system.ask(reader, d.question)
            self.assertEqual(answer["citations"][0]["id"], d.id, d.question)

    def test_size_limits(self):
        for docs, days in ((10, 30), (5000, 30), (400, 3)):
            with self.assertRaises(ValueError):
                build_company(1, docs, days)


if __name__ == "__main__":
    unittest.main()
