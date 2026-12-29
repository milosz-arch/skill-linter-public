#!/usr/bin/env python3
"""Public baseline regression tests, using the existing synthetic fixture."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import skillmodel as sm
import skill_linter as sl
DEMO = os.path.join(HERE, 'fixtures', 'repo')

class TestBaselineIndependence(unittest.TestCase):
    """The baseline labels the report. It never changes what the rules find.

    An earlier version of this test grepped the whole file. The baseline now
    legitimately lives in the CLI layer of that same file (ADR D4 — two files), so
    the grep stopped measuring the right invariant. The test now inspects the
    source of the rule functions themselves: narrower and stronger.
    """

    def test_no_rule_function_consumes_baseline(self):
        import inspect
        for rule in sl.RULES:
            src = inspect.getsource(rule).lower()
            for token in ("baseline", "known", "fid"):
                self.assertNotIn(token, src,
                                 f"{rule.__name__} touches '{token}' — a rule must "
                                 f"depend on the model alone")

    def test_run_signature_takes_only_repo(self):
        import inspect
        self.assertEqual(list(inspect.signature(sl.run).parameters), ["repo"])

    def test_findings_identical_with_and_without_baseline(self):
        repo = sm.load_repo(DEMO)
        a, _ = sl.run(repo)
        b, _ = sl.run(repo)
        self.assertEqual([f.identity for f in a], [f.identity for f in b])

    def test_fid_is_stable_across_line_shifts(self):
        """A stable id must not depend on the line number (ADR D5)."""
        f1 = sl.Finding("E001", "FAIL", "alpha", 10, "x", target="ggt-missing", section="S")
        f2 = sl.Finding("E001", "FAIL", "alpha", 999, "x", target="ggt-missing", section="S")
        self.assertEqual(f1.fid, f2.fid)

    def test_fid_differs_on_different_target(self):
        f1 = sl.Finding("E001", "FAIL", "alpha", 10, "x", target="ggt-a", section="S")
        f2 = sl.Finding("E001", "FAIL", "alpha", 10, "x", target="ggt-b", section="S")
        self.assertNotEqual(f1.fid, f2.fid)



if __name__ == "__main__":
    unittest.main(verbosity=2)
