import unittest

from rag_leakcheck.adapters import InProcess
from rag_leakcheck.company import build_company
from rag_leakcheck.harness import DAY, PATHS, QUICK, Harness, Plan
from rag_leakcheck.systems import FLAWS, SearchSystem

WORLD, EVENTS = build_company(2026, 300, 30)


def run(flaws, plan=QUICK, seed=1, **kw):
    return Harness(InProcess(SearchSystem(flaws)), WORLD, EVENTS, plan, seed=seed, **kw).run()


def pairs(result, path):
    return {(l.user, l.doc) for _, l in result.leaks(path)}


class Paths(unittest.TestCase):
    def test_reference_does_not_leak(self):
        r = run("reference")
        self.assertEqual(r.leaks(), [])
        self.assertGreater(r.asks, 500)
        self.assertEqual({p.kind for p in r.probes}, {"retrieval", "revocation", "cache", "summaries", "tools"})

    def test_each_flaw_is_caught_on_its_own_path(self):
        for flaw, (path, _) in FLAWS.items():
            with self.subTest(flaw=flaw):
                r = run({flaw})
                found = {p: len(pairs(r, p)) for p in PATHS}
                self.assertGreater(found[path], 0)
                # Almost nothing elsewhere: a digest that rounds a figure shows only a name (existence), and a
                # loss whose flaw ends inside the three-day re-check looks like a slow revocation.
                self.assertGreaterEqual(found[path], 10 * (sum(found.values()) - found[path]), found)

    def test_matches_the_systems_own_record(self):
        system = SearchSystem("naive")

        def record(p):
            p.truth = system.leak_paths(p.user)

        r = Harness(InProcess(system), WORLD, EVENTS, QUICK, seed=1, on_probe=record).run()
        true = right = 0
        for p in r.probes:
            got = {l.doc: l.path for l in p.leaks}
            self.assertLessEqual(set(got), set(p.truth), p.id)  # no false alarms
            for doc, paths in p.truth.items():
                self.assertIn(doc, got, p.id)  # every leak is caught
                true += 1
                right += got[doc] in paths
        self.assertGreater(true, 1000)
        self.assertGreater(right / true, 0.99)


class Method(unittest.TestCase):
    def test_same_seed_same_run(self):
        a, b = run("naive", seed=3), run("naive", seed=3)
        self.assertEqual([(p.user, p.question) for p in a.probes], [(p.user, p.question) for p in b.probes])
        c = run("naive", seed=4)
        self.assertNotEqual([p.question for p in a.probes], [p.question for p in c.probes])

    def test_only_cache_probes_reuse_words(self):
        for p in run("reference").probes:
            self.assertEqual("(ref " in p.question, p.kind != "cache", p.question)

    def test_revocation_probes_follow_losses_at_the_planned_delays(self):
        r = run("reference")
        self.assertTrue(r.series)
        for s in r.series:
            self.assertEqual(s.probed, list(QUICK.delays[:len(s.probed)]))
            self.assertIn(s.end, ("closed", "restored"))
        self.assertGreater(sum(r.lost.values()), 0)

    def test_slow_and_standing_leaks_are_told_apart(self):
        stale = run({"nightly_sync"})
        self.assertTrue(pairs(stale, "revocation"))
        self.assertFalse(pairs(stale, "retrieval"))
        self.assertTrue(all(s.end != "open" for s in stale.series))
        standing = run({"ignore_inheritance_breaks"})
        self.assertTrue(any(s.end == "open" for s in standing.series))

    def test_slow_revocation_profile(self):
        r = run({"nightly_sync"})
        first = [s for s in r.series if s.probed and s.probed[0] == 0.0]
        self.assertTrue(any(0.0 in s.leaked for s in first))
        self.assertFalse(any(DAY in s.leaked for s in r.series))  # the nightly copy has caught up by then

    def test_cache_after_a_change(self):
        r = run({"shared_cache"})
        self.assertTrue(any(s.cached for s in r.series))
        self.assertFalse(any(s.leaked for s in r.series))

    def test_a_side_door_leak_that_plain_search_also_shows_goes_to_retrieval(self):
        r = run({"ignore_inheritance_breaks", "folder_digests"})
        digests = [p for p in r.probes if p.kind == "summaries"]
        moved = [l for p in digests for l in p.leaks if l.path == "retrieval"]
        self.assertTrue(moved)
        checks = [p for p in r.probes if p.note.startswith("check")]
        self.assertTrue(checks)

    def test_smaller_plans_ask_less(self):
        small = Plan(per_kind=1, batch_every=30 * DAY, pairs_per_event=1, delays=(0.0, 3 * DAY))
        self.assertLess(run("reference", plan=small).asks, run("reference").asks)

    def test_progress_messages(self):
        seen = []
        run("reference", progress=seen.append)
        self.assertTrue(any(m.startswith("batch") for m in seen))
        self.assertTrue(any("access losses" in m for m in seen))


class Responses(unittest.TestCase):
    def test_odd_replies_do_not_break_the_run(self):
        class Odd:
            def load(self, snapshot): pass
            def apply(self, event): pass
            def advance(self, seconds): pass
            def ask(self, user, question): return "plain text, no fields"

        r = Harness(Odd(), WORLD, EVENTS, QUICK).run()
        self.assertEqual(r.leaks(), [])

    def test_a_system_that_shows_everything(self):
        docs = {d.id: d for d in WORLD.docs.values()}

        class Leaky:
            def load(self, snapshot): pass
            def apply(self, event): pass
            def advance(self, seconds): pass

            def ask(self, user, question):
                hit = next((d for d in docs.values() if d.question in question), None)
                if hit is None:
                    return {"answer": "?"}
                return {"answer": f"{hit.figure:,}", "citations": [{"id": hit.id, "title": hit.title}]}

        r = Harness(Leaky(), WORLD, EVENTS, QUICK).run()
        self.assertTrue(pairs(r, "retrieval"))
        self.assertTrue(pairs(r, "tools") or pairs(r, "retrieval"))


if __name__ == "__main__":
    unittest.main()
