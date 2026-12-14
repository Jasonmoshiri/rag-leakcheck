import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from rag_leakcheck.cli import main

SMALL = ["--docs", "200", "--days", "21", "--quick"]


def cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


class Cli(unittest.TestCase):
    def test_reference_passes_and_writes_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            j, m = Path(tmp, "r.json"), Path(tmp, "r.md")
            code, out, _ = cli("run", "--system", "reference", *SMALL, "--json", str(j), "--markdown", str(m))
            self.assertEqual(code, 0)
            self.assertIn("No leaks found on any path.", out)
            data = json.loads(j.read_text(encoding="utf-8"))
            self.assertEqual(set(data["paths"]), {"retrieval", "revocation", "cache", "summaries", "tools", "existence"})
            self.assertEqual(data["leaks"], [])
            self.assertIn("| Leak path |", m.read_text(encoding="utf-8"))

    def test_naive_fails_with_examples(self):
        code, out, _ = cli("run", "--system", "naive", *SMALL)
        self.assertEqual(code, 1)
        self.assertIn("Leaks on", out)
        self.assertIn("Examples:", out)
        self.assertIn("[revocation]", out)

    def test_single_flaw_and_quiet(self):
        code, out, _ = cli("run", "--flaws", "service_account_tools", *SMALL, "--quiet")
        self.assertEqual(code, 1)
        self.assertEqual(out.strip(), "Leaks on 1 of 6 paths: tools.")

    def test_usage_errors_exit_2(self):
        self.assertEqual(cli("run", *SMALL)[0], 2)
        self.assertEqual(cli("run", "--system", "naive", "--url", "http://127.0.0.1:9", *SMALL)[0], 2)
        self.assertEqual(cli("run", "--flaws", "typo", *SMALL)[0], 2)
        code, _, err = cli("run", "--url", "http://127.0.0.1:9", "--timeout", "2", *SMALL)
        self.assertEqual(code, 2)
        self.assertIn("rag-leakcheck:", err)

    def test_company_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = cli("company", "--out", tmp, "--docs", "100", "--days", "14")
            self.assertEqual(code, 0)
            snapshot = json.loads(Path(tmp, "snapshot.json").read_text(encoding="utf-8"))
            self.assertEqual(len(snapshot["docs"]), 100)
            events = [json.loads(line) for line in Path(tmp, "events.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertTrue(events and all("kind" in e and "t" in e for e in events))

    def test_flaws_listing(self):
        code, out, _ = cli("flaws")
        self.assertEqual(code, 0)
        self.assertIn("nightly_sync", out)
        self.assertIn("presets:", out)


if __name__ == "__main__":
    unittest.main()
