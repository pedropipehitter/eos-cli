#!/usr/bin/env python3
"""Tests for the decisions in watch_gh.py. No network."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import watch_gh  # noqa: E402


class Verdicts(unittest.TestCase):
    def check(self, statuses, **kw):
        runs = iter([(s, "output") for s in statuses])
        with mock.patch.object(watch_gh, "run_tests", lambda gh: next(runs)), \
             mock.patch.object(watch_gh.gh_release, "download", kw.get("download", lambda v, f: v)), \
             mock.patch.object(watch_gh.gh_release, "newest", kw.get("newest", lambda: "2.0.0")):
            return watch_gh.check("1.0.0")[0]

    def test_outcomes(self):
        self.assertEqual(self.check([], newest=lambda: "1.0.0"), "unchanged")
        self.assertEqual(self.check([0, 0]), "passes")
        self.assertEqual(self.check([0, 1]), "breaks")
        self.assertEqual(self.check([0, 3]), "update-check")

    def test_trouble_is_never_a_break(self):
        offline = mock.Mock(side_effect=OSError("offline"))
        self.assertEqual(self.check([], newest=offline), "inconclusive")
        self.assertEqual(self.check([], download=offline), "inconclusive")
        for recorded in (1, 3):
            for new in (0, 1, 3):
                self.assertEqual(self.check([recorded, new]), "inconclusive")
        self.assertEqual(self.check([0, -9]), "inconclusive")


class Reports(unittest.TestCase):
    def setUp(self):
        self.issues = []

    def api(self, method, path, body=None):
        if method == "GET":
            return self.issues
        if method == "PATCH":
            issue = next(i for i in self.issues if path.endswith(f"/{i['number']}"))
            issue.update(body)
            return issue
        self.issues.append({"number": len(self.issues) + 1, "state": "open", **body})
        return self.issues[-1]

    def report(self, verdict, version):
        watch_gh.report(verdict, "1.0.0", version, "output", api=self.api)
        return [i["title"] for i in self.issues]

    def test_same_break_is_reported_once_even_after_closing(self):
        self.assertEqual(self.report("breaks", "2.0.0"), ["gh 2.0.0 breaks eos"])
        self.issues[0]["state"] = "closed"
        self.assertEqual(len(self.report("breaks", "2.0.0")), 1)
        self.assertEqual(len(self.report("breaks", "2.1.0")), 2)

    def test_open_works_issue_moves_to_the_newest_version(self):
        self.report("passes", "2.0.0")
        self.assertEqual(self.report("passes", "2.1.0"),
                         ["gh 2.1.0 works with eos: raise the recorded version"])


if __name__ == "__main__":
    unittest.main()
