#!/usr/bin/env python3
"""
Unit tests for the rules, run against the synthetic repository.

test_parity.py guards against the refactor weakening detection. These guard that
the rules do what the contract says they do.
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import skillmodel as sm      # noqa: E402
import skill_linter as sl    # noqa: E402

REPO = os.path.join(HERE, "fixtures", "repo")


def findings():
    f, _ = sl.run(sm.load_repo(REPO))
    return f


def pick(code=None, sev=None, skill=None):
    return [x for x in findings()
            if (code is None or x.code == code)
            and (sev is None or x.severity == sev)
            and (skill is None or x.skill == skill)]


class TestE001Contract(unittest.TestCase):
    """The `uses:` contract from ADR D2, enforced at the rule level."""

    def test_declared_dependency_not_mentioned_in_prose_produces_nothing(self):
        """`alpha` declares `gamma-writer` and never mentions it.

        This is the pivotal clause: no FAIL, no WARN, nothing at all.
        """
        for f in findings():
            self.assertNotEqual(f.target, "gamma-writer",
                                f"contract broken: {f.code}/{f.severity} — {f.message}")

    def test_missing_declared_dependency_is_fail(self):
        repo = sm.load_repo(REPO)
        s = repo.skills["alpha"]
        broken = sm.replace(s, uses=("nie-istnieje",), refs=s.refs + (
            sm.Ref(target="nie-istnieje", kind="declared", line=1, resolves=False),))
        repo2 = sm.Repo(root=repo.root, skills={**repo.skills, "alpha": broken},
                        by_name=repo.by_name, graph=repo.graph, catalog=repo.catalog)
        got = [f for f in sl.rule_e001(repo2)
               if f.target == "nie-istnieje" and f.severity == "FAIL"]
        self.assertEqual(len(got), 1)

    def test_namespaced_dead_prose_reference_is_fail(self):
        got = pick("E001", "FAIL", "alpha")
        self.assertEqual({f.target for f in got}, {"ggt-missing"})

    def test_non_namespaced_dead_prose_reference_is_not_reported(self):
        """`delta-helper` does not exist but has no prefix — deliberate FN (Annex A)."""
        self.assertEqual([f for f in findings() if f.target == "delta-helper"], [])

    def test_prose_mention_without_uses_is_warn(self):
        got = pick("E001", "WARN", "gamma-writer")
        self.assertIn("validator", {f.target for f in got})

    def test_prose_mention_present_in_uses_is_silent(self):
        """`alpha` mentions `beta` and declares it — no finding of any kind."""
        self.assertEqual([f for f in pick(skill="alpha") if f.target == "beta"], [])

    def test_self_reference_is_ignored_by_rule(self):
        self.assertEqual([f for f in pick(skill="validator") if f.target == "validator"], [])


class TestE005SplitFromE010(unittest.TestCase):

    def test_thin_description_is_not_e005(self):
        """`quiet` has a useless description. That is routing, not schema."""
        self.assertEqual(pick("E005", skill="quiet"), [])

    def test_thin_description_is_e010_warn(self):
        got = pick("E010", "WARN", "quiet")
        self.assertEqual(len(got), 1)
        self.assertIn("insufficient evidence of well-defined routing", got[0].message)

    def test_e010_never_fails(self):
        self.assertEqual(pick("E010", "FAIL"), [])

    def test_e010_does_not_claim_unreachable(self):
        for f in pick("E010"):
            self.assertNotIn("unreachable", f.message.lower())
            self.assertNotIn("nieosiągaln", f.message.lower())

    def test_skills_with_trigger_evidence_have_no_e010(self):
        self.assertEqual({f.skill for f in pick("E010")}, {"quiet"})


class TestE008RequiresTags(unittest.TestCase):

    def test_tagged_params_with_equal_values_are_silent(self):
        self.assertEqual(pick("E008", "FAIL"), [])

    def test_conflicting_tagged_param_is_fail(self):
        repo = sm.load_repo(REPO)
        a = repo.skills["alpha"]
        clash = sm.replace(repo.skills["beta"], constraints=(
            sm.Constraint(param="outreach.inmail.length", raw="300-400 words",
                          lo=300.0, hi=400.0, unit="words", line=7),))
        repo2 = sm.Repo(root=repo.root, skills={**repo.skills, "beta": clash},
                        by_name=repo.by_name, graph=repo.graph, catalog=repo.catalog)
        got = [f for f in sl.rule_e008(repo2) if f.severity == "FAIL"]
        self.assertEqual({f.target for f in got}, {"outreach.inmail.length"})
        self.assertEqual(len(got), 2, "both sides of the conflict must be reported")

    def test_untagged_constraint_is_never_fail(self):
        self.assertEqual([f for f in pick("E008", "FAIL") if f.target == "90–120 seconds"], [])

    def test_param_outside_catalog_is_warn(self):
        repo = sm.load_repo(REPO)
        s = repo.skills["alpha"]
        typo = sm.replace(s, constraints=(
            sm.Constraint(param="outreach.inmail.lenght", raw="150-200 words",
                          lo=150.0, hi=200.0, unit="words", line=40),))
        repo2 = sm.Repo(root=repo.root, skills={**repo.skills, "alpha": typo},
                        by_name=repo.by_name, graph=repo.graph, catalog=repo.catalog)
        got = [f for f in sl.rule_e008(repo2) if f.severity == "WARN"]
        self.assertIn("outreach.inmail.lenght", {f.target for f in got})


class TestRuleLayerHygiene(unittest.TestCase):

    def test_rules_do_not_parse_text(self):
        """The rule layer must not carry its own regexes over SKILL.md text."""
        src = open(os.path.join(os.path.dirname(HERE), "skill_linter.py"),
                   encoding="utf-8").read()
        self.assertNotIn("re.compile", src)
        self.assertNotIn("import re", src)

    def test_no_cycle_detection(self):
        src = open(os.path.join(os.path.dirname(HERE), "skill_linter.py"),
                   encoding="utf-8").read().lower()
        for token in ("cycle", "cykl", "topological", "dfs"):
            self.assertNotIn(token, src)

    def test_findings_are_deterministic(self):
        self.assertEqual([f.identity for f in findings()],
                         [f.identity for f in findings()])

    def test_every_finding_has_identity(self):
        for f in findings():
            self.assertTrue(f.code and f.severity and f.skill)
            self.assertIn(f.severity, ("FAIL", "WARN"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
