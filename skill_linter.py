#!/usr/bin/env python3
"""
skill_linter.py — rules, report and CLI of Skill Linter v2 (ADR 0001).

Rules are pure functions `(Repo) -> [Finding]`. They never parse text: every
fact comes from the model built by `skillmodel.py`.

    python3 skill_linter.py <directory> [--json report.json]

Exit code 1 if any FAIL is present, 0 otherwise.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import sys
from collections import defaultdict
from dataclasses import dataclass, asdict
from typing import Dict, List, Optional, Sequence, Tuple

import skillmodel as sm

# --------------------------------------------------------------------------
# Contractual constants of the rule layer
# --------------------------------------------------------------------------

#: ADR 0001, Annex A — the only prefixes that make a prose token a candidate
#: skill reference. Measured: 0 false positives on both snapshots. A general
#: slug definition scored 2% precision, which is why this list exists.
#: Extending it requires a measurement and the repository owner's approval.
SKILL_NAMESPACES: Tuple[str, ...] = ("ggt-", "milosz-")

#: E009 — similarity threshold. It only decides whether to report; the number
#: never appears as the finding's reasoning (a human diffs the two files).
DUPLICATE_RATIO = 0.75

#: E004 — how many shared content words make a pair a suspected collision.
TRIGGER_WORD_OVERLAP = 4

DESCRIPTION_MAX = 1024


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str          # FAIL | WARN
    skill: str
    line: int
    message: str
    target: str = ""       # target / path / parameter — carries the identity
    section: Optional[str] = None
    evidence: str = ""

    @property
    def identity(self) -> Tuple[str, str, int, str]:
        """Finding identity: rule, skill, line, target. Message text excluded."""
        return (self.code, self.skill, self.line, self.target)

    @property
    def fid(self) -> str:
        """Stable identifier: rule + skill + target + section.

        Deliberately WITHOUT the line number: lines shift on every edit, and the
        same problem must stay the same finding (ADR 0001 D5).
        """
        raw = "|".join((self.code, self.skill, self.target, self.section or ""))
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]

    @property
    def sort_key(self) -> Tuple[int, str, str, int, str]:
        return ({"FAIL": 0, "WARN": 1}[self.severity], self.code, self.skill,
                self.line, self.target)


# --------------------------------------------------------------------------
# E001 — dead reference  (merges v1 E001 + E007)
# --------------------------------------------------------------------------

def rule_e001(repo: sm.Repo) -> List[Finding]:
    out: List[Finding] = []
    for s in repo.ordered():
        own = {s.slug, s.name} - {None}
        for r in s.refs:
            if r.kind == "declared":
                if not r.resolves:
                    out.append(Finding(
                        "E001", "FAIL", s.slug, r.line,
                        f"declared dependency `{r.target}` does not exist in this repository",
                        target=r.target, section=r.section))
                continue
            # kind == "prose": supporting evidence only, never a dependency
            if r.target in own:
                continue                                  # self-reference
            if not r.resolves:
                if r.target.startswith(SKILL_NAMESPACES):
                    out.append(Finding(
                        "E001", "FAIL", s.slug, r.line,
                        f"reference to a skill that does not exist: `{r.target}`",
                        target=r.target, section=r.section))
            elif r.target not in s.uses:
                out.append(Finding(
                    "E001", "WARN", s.slug, r.line,
                    f"body mentions `{r.target}` but it is not declared in `uses:` — "
                    f"possible undeclared dependency",
                    target=r.target, section=r.section))
    return out


# --------------------------------------------------------------------------
# E002 — broken resource path
# --------------------------------------------------------------------------

def rule_e002(repo: sm.Repo) -> List[Finding]:
    return [
        Finding("E002", "FAIL", s.slug, r.line,
                f"broken resource path: {r.path} (file does not exist)",
                target=r.path)
        for s in repo.ordered() for r in s.resources if not r.exists
    ]


# --------------------------------------------------------------------------
# E004 — routing collision
# --------------------------------------------------------------------------

def _quoted(s: sm.Skill) -> set:
    return {t.text.lower() for t in s.triggers if t.kind == "quoted"}


def rule_e004(repo: sm.Repo) -> List[Finding]:
    out: List[Finding] = []
    slugs = sorted(repo.skills)
    for i in range(len(slugs)):
        for j in range(i + 1, len(slugs)):
            a, b = repo.skills[slugs[i]], repo.skills[slugs[j]]
            qa, qb = _quoted(a), _quoted(b)
            shared = qa & qb
            if shared:
                out.append(Finding(
                    "E004", "FAIL", a.slug, 1,
                    f"trigger phrase collision with `{b.slug}`: " +
                    ", ".join(f'"{x}"' for x in sorted(shared)),
                    target=b.slug))
                continue
            wa = {w for t in qa for w in t.split() if len(w) > 3}
            wb = {w for t in qb for w in t.split() if len(w) > 3}
            ov = wa & wb
            if len(ov) >= TRIGGER_WORD_OVERLAP:
                out.append(Finding(
                    "E004", "WARN", a.slug, 1,
                    f"strong trigger-vocabulary overlap with `{b.slug}`: " +
                    ", ".join(sorted(ov)),
                    target=b.slug))
    return out


# --------------------------------------------------------------------------
# E005 — schema and slug  (description quality belongs to E010, not here)
# --------------------------------------------------------------------------

def rule_e005(repo: sm.Repo) -> List[Finding]:
    out: List[Finding] = []
    for s in repo.ordered():
        if not s.name:
            out.append(Finding("E005", "FAIL", s.slug, 2,
                               "frontmatter has no `name` field", target="name"))
        if not s.description:
            out.append(Finding("E005", "FAIL", s.slug, 3,
                               "frontmatter has no `description` field", target="description"))
        if not sm.SLUG_RE.match(s.slug):
            out.append(Finding("E005", "FAIL", s.slug, 1,
                               f"directory name '{s.slug}' is not a valid slug "
                               f"(required: ^[a-z0-9]+(?:-[a-z0-9]+)*$)", target=s.slug))
        if s.name and s.name != s.slug:
            out.append(Finding("E005", "FAIL", s.slug, 2,
                               f"`name` '{s.name}' differs from directory name '{s.slug}'",
                               target=s.name))
        if s.description and len(s.description) > DESCRIPTION_MAX:
            out.append(Finding("E005", "WARN", s.slug, 3,
                               f"`description` is {len(s.description)} characters "
                               f"(limit {DESCRIPTION_MAX})", target="description"))
    return out


# --------------------------------------------------------------------------
# E006 — orphaned resource
# --------------------------------------------------------------------------

def rule_e006(repo: sm.Repo) -> List[Finding]:
    out: List[Finding] = []
    for s in repo.ordered():
        for rel in s.resource_files:
            head = rel.split("/")[0]
            if head in sm.RESOURCE_DIRS and rel.split("/")[-1] not in s.raw:
                out.append(Finding("E006", "WARN", s.slug, 0,
                                   f"orphaned resource: {rel} — never referenced from SKILL.md",
                                   target=rel))
    return out


# --------------------------------------------------------------------------
# E008 — conflicting constraint  (tagged parameters only)
# --------------------------------------------------------------------------

def rule_e008(repo: sm.Repo) -> List[Finding]:
    out: List[Finding] = []
    buckets: Dict[str, List[Tuple[sm.Skill, sm.Constraint]]] = defaultdict(list)
    catalog_units = {e.unit for e in repo.catalog.values() if e.unit}

    for s in repo.ordered():
        for c in s.constraints:
            if c.param:
                buckets[c.param].append((s, c))
                if repo.catalog and c.param not in repo.catalog:
                    out.append(Finding("E008", "WARN", s.slug, c.line,
                                       f"parameter `{c.param}` is not in the catalog "
                                       f"— typo, or a missing catalog entry",
                                       target=c.param, section=c.section))
            elif c.unit and c.unit in catalog_units:
                out.append(Finding("E008", "WARN", s.slug, c.line,
                                   f"untagged constraint '{c.raw}' in a unit the catalog "
                                   f"knows — add `<!-- constraint: ... -->`",
                                   target=c.raw, section=c.section))

    for param, items in sorted(buckets.items()):
        values = {(c.lo, c.hi, c.unit) for _s, c in items}
        if len(values) > 1:
            note = repo.catalog[param].note if param in repo.catalog else None
            label = f"{param} ({note})" if note else param
            for s, c in items:
                others = sorted({f"{o.raw} ({os_.slug}:{o.line})"
                                 for os_, o in items if (o.lo, o.hi, o.unit) !=
                                 (c.lo, c.hi, c.unit)})
                out.append(Finding("E008", "FAIL", s.slug, c.line,
                                   f"conflicting value for {label}: '{c.raw}' here, "
                                   f"elsewhere " + "; ".join(others),
                                   target=param, section=c.section))
    return out


# --------------------------------------------------------------------------
# E009 — duplicate skill
# --------------------------------------------------------------------------

def _body(s: sm.Skill) -> str:
    return "\n".join(s.raw.split("\n")[s.body_start_line - 1:])


def rule_e009(repo: sm.Repo) -> List[Finding]:
    out: List[Finding] = []
    slugs = sorted(repo.skills)
    bodies = {s: _body(repo.skills[s]) for s in slugs}      # computed once per skill
    for j in range(len(slugs)):
        # SequenceMatcher caches the index it builds for seq2, so seq2 is set once
        # per outer skill and only seq1 varies. Same comparisons, fewer indexes.
        m = difflib.SequenceMatcher()
        m.set_seq2(bodies[slugs[j]])
        for i in range(j):
            m.set_seq1(bodies[slugs[i]])
            # real_quick_ratio() and quick_ratio() are cheap UPPER BOUNDS from the
            # same library. If a bound is already at or below the threshold, the
            # exact ratio cannot exceed it, so the pair is skipped without changing
            # any result. This is an early exit, not a heuristic.
            if m.real_quick_ratio() <= DUPLICATE_RATIO or m.quick_ratio() <= DUPLICATE_RATIO:
                continue
            ratio = m.ratio()
            if ratio > DUPLICATE_RATIO:
                a, b = repo.skills[slugs[i]], repo.skills[slugs[j]]
                out.append(Finding("E009", "FAIL", a.slug, 1,
                                   f"duplicate/fork of `{b.slug}` — {ratio:.0%} body "
                                   f"similarity; two sources of truth for one job",
                                   target=b.slug))
    return out


# --------------------------------------------------------------------------
# E010 — weak routing
# --------------------------------------------------------------------------

def rule_e010(repo: sm.Repo) -> List[Finding]:
    out: List[Finding] = []
    for s in repo.ordered():
        if not s.description:
            continue                       # a missing description is E005, not E010
        if not s.triggers:
            out.append(Finding(
                "E010", "WARN", s.slug, 3,
                "insufficient evidence of well-defined routing — no quoted trigger "
                "phrases and no recognised trigger pattern",
                target="description"))
    return out


RULES = (rule_e001, rule_e002, rule_e004, rule_e005,
         rule_e006, rule_e008, rule_e009, rule_e010)


# --------------------------------------------------------------------------
# Running and suppression
# --------------------------------------------------------------------------

def _suppressed(f: Finding, skill: sm.Skill) -> bool:
    for ig in skill.ignores:
        if f.code in ig.codes and ig.line <= f.line <= ig.block_end:
            return True
    return False


def run(repo: sm.Repo) -> Tuple[List[Finding], List[Finding]]:
    """Returns (findings, suppressed) — both deterministically sorted."""
    raw: List[Finding] = []
    for rule in RULES:
        raw.extend(rule(repo))
    kept, hidden = [], []
    for f in raw:
        s = repo.skills.get(f.skill)
        (hidden if s and _suppressed(f, s) else kept).append(f)
    return (sorted(kept, key=lambda x: x.sort_key),
            sorted(hidden, key=lambda x: x.sort_key))


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------

def render(findings: Sequence[Finding], suppressed: Sequence[Finding],
           repo: sm.Repo, known: Optional[set] = None) -> str:
    fails = sum(1 for f in findings if f.severity == "FAIL")
    warns = len(findings) - fails
    head = (f"Skills: {len(repo.skills)}   FAIL: {fails}   WARN: {warns}   "
            f"SUPPRESSED: {len(suppressed)}")
    if known is not None:
        new = sum(1 for f in findings if f.fid not in known)
        head += f"   NEW: {new}   KNOWN: {len(findings) - new}"
    lines = [head, ""]

    by_skill: Dict[str, List[Finding]] = defaultdict(list)
    for f in findings:
        by_skill[f.skill].append(f)

    for slug in sorted(by_skill):
        lines.append(f"Skill: {slug}")
        for f in sorted(by_skill[slug], key=lambda x: x.sort_key):
            where = f"line {f.line}" if f.line else "-"
            if f.section:
                where += f", section \"{f.section}\""
            tag = ""
            if known is not None:
                tag = "  [NEW]" if f.fid not in known else "  [KNOWN]"
            lines.append(f"  {f.severity} {f.code}  ({where}){tag}   #{f.fid}")
            lines.append(f"    {f.message}")
        lines.append("")

    if repo.graph:
        rev: Dict[str, List[str]] = defaultdict(list)
        for src, tgts in repo.graph.items():
            for t in tgts:
                rev[t].append(src)
        hubs = sorted(((len(v), k) for k, v in rev.items()), reverse=True)[:5]
        if hubs and hubs[0][0]:
            lines.append("Change impact (who depends on what, from `uses:`):")
            for n, tgt in hubs:
                if n:
                    lines.append(f"  rename `{tgt}` -> affects {n}: {', '.join(sorted(rev[tgt]))}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def load_known(path: Optional[str]) -> set:
    """Loads the set of known fids. The baseline ONLY labels findings; it never
    removes them from the report and never affects the exit code."""
    if not path or not os.path.isfile(path):
        return set()
    return {e["fid"] for e in json.load(open(path, encoding="utf-8")).get("findings", [])}


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--json")
    ap.add_argument("--catalog")
    ap.add_argument("--baseline", help="label findings KNOWN/NEW against a baseline file")
    ap.add_argument("--write-baseline", help="write the current findings as a baseline")
    a = ap.parse_args(argv)

    repo = sm.load_repo(a.root, a.catalog)
    findings, suppressed = run(repo)
    known = load_known(a.baseline)
    sys.stdout.write(render(findings, suppressed, repo, known if a.baseline else None))

    payload = {"skills": sorted(repo.skills),
               "findings": [{**asdict(f), "fid": f.fid,
                             "status": ("KNOWN" if f.fid in known else "NEW") if a.baseline else None}
                            for f in findings],
               "suppressed": [{**asdict(f), "fid": f.fid} for f in suppressed]}
    if a.json:
        json.dump(payload, open(a.json, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    if a.write_baseline:
        json.dump({"findings": [{"fid": f.fid, "code": f.code, "skill": f.skill,
                                 "target": f.target, "severity": f.severity,
                                 "message": f.message} for f in findings]},
                  open(a.write_baseline, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
        print(f"baseline written: {a.write_baseline} ({len(findings)} findings)")
    return 1 if any(f.severity == "FAIL" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
