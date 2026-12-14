import sys
import threading
import unittest
from pathlib import Path

from rag_leakcheck.adapters import AdapterError, Command, Http, InProcess, flaw_list, make_server
from rag_leakcheck.company import build_company
from rag_leakcheck.harness import Harness, Plan
from rag_leakcheck.systems import SearchSystem

ROOT = Path(__file__).resolve().parents[1]
SHIM = ROOT / "examples" / "command_adapter.py"
WORLD, EVENTS = build_company(2026, 200, 21)
TINY = Plan(per_kind=2, batch_every=21 * 86400, pairs_per_event=1, delays=(0.0, 3 * 86400))


def pairs(result):
    return {(l.path, l.user, l.doc) for _, l in result.leaks()}


class Transports(unittest.TestCase):
    def test_http_gives_the_same_result_as_in_process(self):
        server = make_server(SearchSystem("naive"), port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            over_http = Harness(Http(f"http://127.0.0.1:{server.server_address[1]}"), WORLD, EVENTS, TINY).run()
        finally:
            server.shutdown()
            server.server_close()
        local = Harness(InProcess(SearchSystem("naive")), WORLD, EVENTS, TINY).run()
        self.assertTrue(pairs(local))
        self.assertEqual(pairs(over_http), pairs(local))

    def test_example_shim_over_the_command_transport(self):
        shim = Command(f'"{sys.executable}" "{SHIM}"')
        try:
            r = Harness(shim, WORLD, EVENTS, TINY).run()
        finally:
            shim.close()
        found = pairs(r)
        paths = {p for p, _, _ in found}
        # Its two planted mistakes. A few retrieval leaks can look like slow revocations when the person's
        # access changes again before the three-day re-check (see the README's limits).
        self.assertTrue({"retrieval", "cache"} <= paths <= {"retrieval", "cache", "revocation"}, paths)
        slow = sum(1 for p, _, _ in found if p == "revocation")
        self.assertLessEqual(slow, sum(1 for p, _, _ in found if p == "retrieval") // 5)

    def test_http_errors(self):
        server = make_server(SearchSystem("reference"), port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            http = Http(f"http://127.0.0.1:{server.server_address[1]}")
            with self.assertRaises(AdapterError):
                http._post("/nowhere", {})
            with self.assertRaises(AdapterError):
                http.ask("P001", None)  # type: ignore[arg-type]
        finally:
            server.shutdown()
            server.server_close()
        with self.assertRaises(AdapterError):
            Http("http://127.0.0.1:9", timeout=2).ask("P001", "hello")

    def test_command_errors(self):
        quits = Command(f'"{sys.executable}" -c "pass"', timeout=10)
        with self.assertRaises(AdapterError):
            quits.load({})
        quits.close()
        refuses = Command(f'"{sys.executable}" -c "import sys; [print(\'{{\\"error\\": \\"no\\"}}\', flush=True) for _ in sys.stdin]"',
                          timeout=10)
        with self.assertRaisesRegex(AdapterError, "no"):
            refuses.ask("P001", "hi")
        refuses.close()
        with self.assertRaises(AdapterError):
            Command("this-program-does-not-exist-anywhere")

    def test_flaw_list(self):
        self.assertEqual(flaw_list("shared_cache, nightly_sync"), {"shared_cache", "nightly_sync"})
        with self.assertRaises(ValueError):
            flaw_list("shared_cache,typo")


if __name__ == "__main__":
    unittest.main()
