#!/usr/bin/env python3
"""
Tests for the parse -> model layer (ADR 0001).

These target the BOUNDARIES fixed in the ADR, not line coverage. Every test that
defends a contractual clause names it in its docstring.

Run:  python3 -m unittest discover -s tests -v
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import skillmodel as sm  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "repo")


def load():
    return sm.load_repo(FIXTURES)


# ==========================================================================
# BOUNDARY 1 — `uses:` is the source of truth for dependencies (ADR D2)
# ==========================================================================

class TestUsesIsSourceOfTruth(unittest.TestCase):

    def test_uses_parsed_from_dash_list(self):
        s = load().skills["alpha"]
        self.assertEqual(s.uses, ("beta", "gamma-writer"))

    def test_uses_parsed_from_inline_list(self):
        s = load().skills["gamma-writer"]
        self.assertEqual(s.uses, ("beta",))

    def test_missing_uses_is_empty_not_none(self):
        s = load().skills["beta"]
        self.assertEqual(s.uses, ())

    def test_graph_is_built_from_uses_only(self):
        """The graph takes edges ONLY from `uses:`, never from prose.

        `alpha` mentions `delta-helper` in the body; that token must never become
        a graph edge, because it was not declared.
        """
        g = load().graph
        self.assertEqual(g["alpha"], ("beta", "gamma-writer"))
        self.assertNotIn("delta-helper", g["alpha"])

    def test_declared_ref_exists_for_every_use(self):
        s = load().skills["alpha"]
        self.assertEqual({r.target for r in s.declared_refs}, {"beta", "gamma-writer"})

    def test_declared_ref_records_resolution(self):
        s = load().skills["alpha"]
        by = {r.target: r for r in s.declared_refs}
        self.assertTrue(by["beta"].resolves)
        self.assertTrue(by["gamma-writer"].resolves)


# ==========================================================================
# BOUNDARY 2 — a missing prose mention is NOT a defect (ADR D2)
# ==========================================================================

class TestProseMentionNotRequired(unittest.TestCase):

    def test_declared_dependency_absent_from_prose(self):
        """`gamma-writer` is in `uses:` and deliberately never appears in the body.

        The contract: this is not a problem. The model must show the dependency as
        declared and produce NO trace the rule layer could read as an absence.
        """
        s = load().skills["alpha"]
        self.assertIn("gamma-writer", s.uses)
        self.assertNotIn("gamma-writer", {r.target for r in s.prose_refs})

    def test_model_exposes_no_unused_declaration_signal(self):
        """The model has no `used_in_prose` or `unused` field.

        If one existed, somebody would build a WARN on it that forces authors to
        write filler text. This test defends the absence of the field, not a value.
        """
        fields = set(sm.Ref.__dataclass_fields__)
        for forbidden in ("used_in_prose", "unused", "mentioned", "orphan_declaration"):
            self.assertNotIn(forbidden, fields)

    def test_body_start_excludes_frontmatter_from_prose_scan(self):
        """A `uses:` entry in the frontmatter must never count as prose."""
        s = load().skills["alpha"]
        for r in s.prose_refs:
            self.assertGreaterEqual(r.line, s.body_start_line)


# ==========================================================================
# BOUNDARY 3 — a prose mention without `uses:` is detectable (ADR E001 WARN)
# ==========================================================================

class TestUndeclaredDependencyDetectable(unittest.TestCase):

    def test_prose_only_reference_is_captured(self):
        s = load().skills["alpha"]
        targets = {r.target for r in s.prose_refs}
        self.assertIn("delta-helper", targets)
        self.assertNotIn("delta-helper", s.uses)

    def test_unresolvable_prose_reference_is_marked(self):
        """`delta-helper` does not exist — the model records the fact, not a severity."""
        s = load().skills["alpha"]
        ref = next(r for r in s.prose_refs if r.target == "delta-helper")
        self.assertFalse(ref.resolves)

    def test_resolvable_prose_reference_is_marked(self):
        s = load().skills["alpha"]
        ref = next(r for r in s.prose_refs if r.target == "beta")
        self.assertTrue(ref.resolves)

    def test_model_assigns_no_severity(self):
        """The model layer has no notion of FAIL/WARN — that belongs to the rules."""
        s = load().skills["alpha"]
        for r in s.prose_refs:
            self.assertFalse(hasattr(r, "severity"))
            self.assertFalse(hasattr(r, "code"))

    def test_self_reference_is_recorded_as_fact(self):
        """`validator` mentions its own name. The model records it.

        Filtering a self-reference is a rule decision, not an extractor one.
        """
        s = load().skills["validator"]
        self.assertIn("validator", {r.target for r in s.prose_refs})


# ==========================================================================
# BOUNDARY 4 — tools, commands and ordinary prose are not skill references
# ==========================================================================

class TestNoFalseSkillReferences(unittest.TestCase):

    def setUp(self):
        self.targets = {r.target for r in load().skills["alpha"].prose_refs}

    def test_tool_names_with_underscores_excluded_by_slug_shape(self):
        """`javascript_tool` fails SLUG_RE, with no tool allowlist anywhere.

        This replaces v1's `"_" in tok` heuristic: an underscore is not part of
        the formal slug shape, so the question never arises.
        """
        for tool in ("javascript_tool", "browser_batch", "post_sourcing_candidates_to_ats"):
            self.assertNotIn(tool, self.targets)
            self.assertIsNone(sm.SLUG_RE.match(tool))

    def test_hyphenated_english_compounds_excluded(self):
        for word in ("follow-up", "nice-to-have", "human-in-the-loop"):
            self.assertNotIn(word, self.targets)

    def test_numeric_ranges_are_not_slugs(self):
        """`150-200` has the shape of a slug; the missing letter disqualifies it."""
        for tok in ("150-200", "60-80", "90-120"):
            self.assertNotIn(tok, self.targets)

    def test_fenced_code_block_is_not_prose(self):
        self.assertNotIn("phantom-skill", self.targets)

    def test_file_paths_are_not_skill_references(self):
        for tok in ("missing_tool", "manual", "scripts", "references"):
            self.assertNotIn(tok, self.targets)

    def test_single_word_must_resolve_to_be_a_candidate(self):
        """An unresolvable single word is indistinguishable from ordinary prose.

        Deliberate false negative: a typo in a single-word skill name will not be
        caught in the body.
        """
        s = load().skills["validator"]
        targets = {r.target for r in s.prose_refs}
        self.assertNotIn("alphabet", targets)
        self.assertNotIn("losowe", targets)
        self.assertIn("validator", targets)

    def test_inline_code_flag_is_recorded(self):
        s = load().skills["alpha"]
        ref = next(r for r in s.prose_refs if r.target == "delta-helper")
        self.assertTrue(ref.in_code)


# ==========================================================================
# BOUNDARY 5 — named constraints without canonical values (ADR D3)
# ==========================================================================

class TestNamedConstraints(unittest.TestCase):

    def test_tagged_constraints_carry_param_name(self):
        s = load().skills["alpha"]
        named = {c.param: c for c in s.constraints if c.param}
        self.assertEqual(set(named), {"outreach.dm.length", "outreach.inmail.length"})

    def test_value_comes_from_skill_md_not_catalog(self):
        s = load().skills["alpha"]
        c = next(c for c in s.constraints if c.param == "outreach.inmail.length")
        self.assertEqual((c.lo, c.hi, c.unit), (150.0, 200.0, "words"))

    def test_catalog_entry_has_no_value_field(self):
        """The catalog is a dictionary of names and units. It cannot hold a value."""
        self.assertNotIn("value", sm.CatalogEntry.__dataclass_fields__)
        self.assertEqual(set(sm.CatalogEntry.__dataclass_fields__), {"name", "unit", "note"})

    def test_catalog_is_loaded_with_units_only(self):
        cat = load().catalog
        self.assertEqual(set(cat), {"outreach.dm.length", "outreach.inmail.length", "jd.length"})
        self.assertEqual(cat["outreach.dm.length"].unit, "words")
        self.assertEqual(cat["jd.length"].unit, "pages")

    def test_catalog_with_value_is_rejected(self):
        """A catalog file carrying `value:` breaks D3 and must be rejected loudly."""
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False, encoding="utf-8") as fh:
            fh.write('bad.param: { unit: words, value: "150-200" }\n')
            p = fh.name
        try:
            with self.assertRaises(ValueError):
                sm.load_catalog(p)
        finally:
            os.unlink(p)

    def test_untagged_constraint_has_param_none(self):
        s = load().skills["alpha"]
        untagged = [c for c in s.constraints if c.param is None]
        self.assertTrue(untagged)
        self.assertEqual(untagged[0].unit, "seconds")

    def test_max_form_has_open_lower_bound(self):
        s = load().skills["beta"]
        c = s.constraints[0]
        self.assertEqual((c.lo, c.hi, c.unit), (None, 2.0, "pages"))

    def test_unit_aliases_normalised(self):
        got = sm.extract_constraints("Has 60-80 slow.\nHas 60–80 words.\nHas 60-80 słów.")
        self.assertEqual({c.unit for c in got}, {"words"})


# ==========================================================================
# BOUNDARY 6 — determinism and stable locations
# ==========================================================================

def snapshot(repo):
    """A full, comparable serialisation of the model."""
    out = []
    for s in repo.ordered():
        out.append((
            s.slug, s.name, s.uses, s.body_start_line,
            tuple((r.target, r.kind, r.line, r.section, r.in_code, r.resolves) for r in s.refs),
            tuple((r.path, r.line, r.exists) for r in s.resources),
            tuple((c.param, c.raw, c.lo, c.hi, c.unit, c.line, c.section) for c in s.constraints),
            tuple((t.text, t.kind) for t in s.triggers),
            tuple((x.heading, x.level, x.line_start, x.line_end) for x in s.sections),
            s.resource_files,
        ))
    return tuple(out)


class TestDeterminism(unittest.TestCase):

    def test_two_loads_are_identical(self):
        self.assertEqual(snapshot(load()), snapshot(load()))

    def test_result_independent_of_walk_order(self):
        """Reversing os.walk order must not change the model by a single bit.

        This is a precondition for stable finding identifiers (D5): if the model
        depended on directory iteration order, the baseline would flicker between
        runs.
        """
        base = snapshot(load())
        real_walk = os.walk

        def reversed_walk(top, *a, **kw):
            for d, dirs, files in list(real_walk(top, *a, **kw)):
                dirs.sort(reverse=True)
                yield d, dirs, sorted(files, reverse=True)

        with mock.patch("skillmodel.os.walk", reversed_walk):
            self.assertEqual(snapshot(load()), base)

    def test_skill_iteration_order_is_sorted(self):
        self.assertEqual([s.slug for s in load().ordered()],
                         sorted(s.slug for s in load().ordered()))

    def test_refs_sorted_by_line_then_kind_then_target(self):
        for s in load().ordered():
            keys = [r.sort_key for r in s.refs]
            self.assertEqual(keys, sorted(keys))

    def test_resource_files_sorted(self):
        s = load().skills["alpha"]
        self.assertEqual(list(s.resource_files), sorted(s.resource_files))

    def test_locations_are_line_numbers_not_offsets(self):
        """A finding's location must be human-readable and stable."""
        s = load().skills["alpha"]
        for r in s.prose_refs:
            self.assertIsInstance(r.line, int)
            self.assertGreater(r.line, 0)

    def test_section_context_available_for_every_body_ref(self):
        """The section carries the context that makes the stable id work (D5)."""
        s = load().skills["alpha"]
        in_sections = [r for r in s.prose_refs
                       if any(x.line_start <= r.line <= x.line_end for x in s.sections)]
        self.assertTrue(in_sections)
        for r in in_sections:
            self.assertIsNotNone(r.section)


# ==========================================================================
# Extractors — detailed behaviour
# ==========================================================================

class TestFrontmatter(unittest.TestCase):

    def test_folded_description_is_joined(self):
        s = load().skills["alpha"]
        self.assertIn("the alpha thing", s.description)
        self.assertNotIn("\n", s.description)

    def test_quoted_description_unquoted(self):
        s = load().skills["beta"]
        self.assertTrue(s.description.startswith("Beta does"))

    def test_kind_is_optional_and_carried(self):
        self.assertEqual(load().skills["alpha"].kind, "skill")
        self.assertIsNone(load().skills["beta"].kind)

    def test_no_frontmatter_returns_empty(self):
        fm, start = sm.parse_frontmatter("# Bez frontmattera\n")
        self.assertEqual(fm, {})
        self.assertEqual(start, 1)


class TestSections(unittest.TestCase):

    def test_sections_extracted_with_ranges(self):
        s = load().skills["alpha"]
        heads = [x.heading for x in s.sections]
        self.assertEqual(heads, ["Alpha", "Tools", "Resources", "Parameters"])

    def test_section_ranges_are_contiguous(self):
        s = load().skills["alpha"]
        for a, b in zip(s.sections, s.sections[1:]):
            self.assertEqual(a.line_end + 1, b.line_start)

    def test_heading_inside_fence_is_not_a_section(self):
        text = "# Real\n\n```\n# Not a heading\n```\n"
        self.assertEqual([x.heading for x in sm.extract_sections(text)], ["Real"])


class TestTriggers(unittest.TestCase):

    def test_quoted_and_pattern_triggers_both_found(self):
        s = load().skills["alpha"]
        self.assertEqual({t.text for t in s.triggers if t.kind == "quoted"},
                         {"the alpha thing", "alpha run", "zrób alfę"})
        self.assertIn("use-when", {t.text for t in s.triggers if t.kind == "pattern"})

    def test_skill_without_trigger_evidence_has_none(self):
        """`quiet` has a description with no quotes and no pattern — zero evidence.

        The model does NOT measure description length: `quiet` has a description,
        it is just useless for routing.
        """
        s = load().skills["quiet"]
        self.assertEqual(s.triggers, ())
        self.assertTrue(s.description)

    def test_length_is_not_a_trigger_signal(self):
        long_but_useless = "x " * 300
        self.assertEqual(sm.extract_triggers(long_but_useless), ())
        self.assertTrue(sm.extract_triggers('Use this when "y".'))


class TestResources(unittest.TestCase):

    def test_existing_and_missing_resources_both_recorded(self):
        s = load().skills["alpha"]
        by = {r.path: r for r in s.resources}
        self.assertTrue(by["references/manual.md"].exists)
        self.assertFalse(by["scripts/missing_tool.py"].exists)

    def test_path_in_code_block_is_still_a_resource(self):
        """An instruction inside a bash block is a genuine file reference."""
        s = load().skills["alpha"]
        lines = {r.line for r in s.resources if r.path == "scripts/missing_tool.py"}
        self.assertGreaterEqual(len(lines), 2)

    def test_path_regex_stops_at_whitespace(self):
        """v1 regression: `scripts/x.py rows.json` was captured as one path."""
        got = sm.extract_resources("python scripts/x.py rows.json\n", "/nonexistent")
        self.assertEqual([r.path for r in got], ["scripts/x.py"])


class TestIgnores(unittest.TestCase):

    def test_directive_parsed_with_codes_and_reason(self):
        text = "<!-- lint-ignore: E003, E008 — two registers -->\nline\nline\n\nafter block\n"
        got = sm.extract_ignores(text)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0].codes, ("E003", "E008"))
        self.assertEqual(got[0].reason, "two registers")
        self.assertEqual((got[0].line, got[0].block_end), (1, 3))


if __name__ == "__main__":
    unittest.main(verbosity=2)
