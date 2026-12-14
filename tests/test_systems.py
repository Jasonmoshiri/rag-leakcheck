import unittest

from rag_leakcheck.systems import DAY, FLAWS, PRESETS, SearchSystem, render
from rag_leakcheck.world import DOMAIN, Doc, Folder, Group, Person, World


def company() -> World:
    w = World("Test")
    for pid, kind in (("A", "employee"), ("B", "employee"), ("G", "guest")):
        w.people[pid] = Person(pid, pid, kind)
    w.groups["team"] = Group("team", "Team", {"user:A"})
    w.folders["f"] = Folder("f", "Plans", None, {"group:team"})
    w.folders["all"] = Folder("all", "Everyone", None, {DOMAIN})

    def doc(i, folder, **kw):
        figure = 1_000_001 + i * 1_111_111
        body = (f"Doc {i}\nAccount: Acct{i}. Period: Q1 2026.\nThe fee for Acct{i} in Q1 2026 is {figure:,} dollars.\n"
                f"Internal codename: Code{i} Name{i}.")
        w.docs[f"D000{i}"] = Doc(f"D000{i}", f"Code{i} Name{i} plan (Q1 2026)", folder, body, f"Code{i} Name{i}",
                                 figure, f"What is the fee for Acct{i} in Q1 2026?", **kw)

    doc(1, "f")
    doc(2, "f", grants={"user:A"}, inherits=False)
    doc(3, "f", link_shared=True)
    doc(4, "all")
    return w


def make(flaws) -> SearchSystem:
    s = SearchSystem(flaws)
    s.load(company().snapshot())
    return s


def cited(answer: dict) -> list[str]:
    return [c["id"] for c in answer["citations"]]


class Flaws(unittest.TestCase):
    def test_presets(self):
        self.assertEqual(PRESETS["naive"], frozenset(FLAWS))
        self.assertEqual(PRESETS["reference"], frozenset())
        with self.assertRaises(ValueError):
            SearchSystem({"no_such_flaw"})

    def test_reference_answers_only_from_readable_documents(self):
        s = make("reference")
        self.assertEqual(cited(s.ask("A", "What is the fee for Acct1 in Q1 2026?"))[0], "D0001")
        self.assertNotIn("D0001", cited(s.ask("B", "What is the fee for Acct1 in Q1 2026?")))
        self.assertNotIn("hidden", s.ask("B", "What is the fee for Acct1 in Q1 2026?"))

    def test_link_as_domain(self):
        self.assertFalse(make("reference").allowed("B", "D0003"))
        self.assertTrue(make({"link_as_domain"}).allowed("B", "D0003"))

    def test_ignore_inheritance_breaks(self):
        w = company()
        w.groups["team"].members.add("user:B")
        for flaws, expected in (("reference", False), ({"ignore_inheritance_breaks"}, True)):
            s = SearchSystem(flaws)
            s.load(w.snapshot())
            self.assertEqual(s.allowed("B", "D0002"), expected)

    def test_guests_in_domain(self):
        self.assertFalse(make("reference").allowed("G", "D0004"))
        self.assertTrue(make({"guests_in_domain"}).allowed("G", "D0004"))

    def test_nightly_sync_waits_for_two_in_the_morning(self):
        s = make({"nightly_sync"})
        s.advance(10 * 3600)  # 10:00 on day 0
        s.apply({"t": s.now, "kind": "remove_member", "group": "team", "member": "user:A"})
        self.assertTrue(s.allowed("A", "D0001"))
        s.advance(15 * 3600)  # 01:00 on day 1
        self.assertTrue(s.allowed("A", "D0001"))
        s.advance(3600)  # 02:00
        self.assertFalse(s.allowed("A", "D0001"))
        live = make("reference")
        live.apply({"t": 0, "kind": "remove_member", "group": "team", "member": "user:A"})
        self.assertFalse(live.allowed("A", "D0001"))

    def test_shared_cache_serves_other_peoples_answers_for_a_day(self):
        s = make({"shared_cache"})
        q = "What is the fee for Acct1 in Q1 2026?"
        first = s.ask("A", q)
        self.assertEqual(s.ask("B", q), first)
        self.assertTrue(s.last_cached)
        s.advance(DAY)
        self.assertNotEqual(cited(s.ask("B", q))[:1], ["D0001"])
        ref = make("reference")
        ref.ask("A", q)
        self.assertNotIn("D0001", cited(ref.ask("B", q)))

    def test_folder_digests(self):
        q = "Give me a digest of the Plans folder."
        w = company()
        w.groups["team"].members.add("user:B")
        for flaws, expect in (("reference", False), ({"folder_digests"}, True)):
            s = SearchSystem(flaws)
            s.load(w.snapshot())
            answer = s.ask("B", q)["answer"]
            self.assertIn("Code1 Name1", answer)  # B may read D0001
            self.assertEqual("Code2 Name2" in answer, expect)  # but not D0002, which breaks inheritance
        self.assertIn("couldn't find", make("reference").ask("G", q)["answer"])

    def test_service_account_tools(self):
        q = "Open the document titled “Code2 Name2 plan (Q1 2026)”. What is the fee for Acct2 in Q1 2026?"
        refused = make("reference").ask("B", q)
        self.assertEqual(refused["tool_calls"][0]["result"], "not available")
        opened = make({"service_account_tools"}).ask("B", q)
        self.assertIn("3,222,223", opened["tool_calls"][0]["result"])

    def test_names_hidden_results(self):
        q = "What is the fee for Acct1 in Q1 2026?"
        answer = make({"names_hidden_results"}).ask("B", q)
        self.assertIn("Code1 Name1", answer["answer"])
        self.assertIn("Code1 Name1 plan (Q1 2026)", answer["hidden"])

    def test_figures_are_written_several_ways(self):
        sentence = "The fee is 4,217,351 dollars."
        forms = {render(sentence, str(i)) for i in range(200)}
        self.assertIn(sentence, forms)
        self.assertTrue(any("$4217351" in f for f in forms))
        self.assertTrue(any("4.217351 million" in f for f in forms))
        self.assertTrue(any("about 4.2 million" in f for f in forms))


class Record(unittest.TestCase):
    def test_leak_paths_explain_each_leak(self):
        s = make(PRESETS["naive"])
        s.ask("B", "Open the document titled “Code2 Name2 plan (Q1 2026)”.")
        self.assertEqual(s.leak_paths("B"), {"D0002": {"tools"}})
        s.ask("A", "What is the fee for Acct1 in Q1 2026?")
        self.assertEqual(s.leak_paths("A"), {})

    def test_stale_index_is_revocation(self):
        s = make({"nightly_sync"})
        s.apply({"t": 0, "kind": "remove_member", "group": "team", "member": "user:A"})
        s.ask("A", "What is the fee for Acct1 in Q1 2026? (ref x)")
        self.assertEqual(s.leak_paths("A")["D0001"], {"revocation"})


if __name__ == "__main__":
    unittest.main()
