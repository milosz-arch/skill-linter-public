#!/usr/bin/env python3
"""
skillmodel.py — the `parse -> model` layer of Skill Linter v2 (ADR 0001, Step 1).

This module EXTRACTS FACTS. It judges nothing: it has no notion of FAIL or WARN,
it does not know that a missing dependency is a defect, and it never assigns
severity. Every such decision belongs to the rule layer.

The boundary is deliberate (ADR 0001 D1): rules are pure functions
`(Repo) -> [Finding]`, and extractors are testable in isolation.

Standard library only — no external dependencies.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Sequence, Tuple

__all__ = [
    "Section", "Ref", "Resource", "Constraint", "Trigger", "Ignore",
    "Skill", "Repo", "CatalogEntry",
    "SLUG_RE", "PROSE_STOPWORDS", "TRIGGER_PATTERNS", "RESOURCE_DIRS",
    "load_repo", "load_skill", "load_catalog",
    "parse_frontmatter", "extract_sections", "extract_uses", "extract_triggers",
    "extract_resources", "extract_constraints", "extract_prose_refs",
    "extract_ignores", "fenced_ranges", "section_of",
]

# --------------------------------------------------------------------------
# Contractual constants
# --------------------------------------------------------------------------

#: ADR 0001, E005 — the only admissible shape for a skill name and its directory.
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

#: The same shape as a token in running text, with word boundaries.
_SLUG_TOKEN_RE = re.compile(r"(?<![\w./-])([a-z0-9]+(?:-[a-z0-9]+)*)(?![\w-])")

RESOURCE_DIRS = ("references", "templates", "scripts", "assets", "examples")

#: A slug must contain a letter, otherwise `150-200` would read as a skill.
_HAS_LETTER_RE = re.compile(r"[a-z]")

#: Extensions that mark a token as a filename rather than a skill.
_FILE_EXT_RE = re.compile(r"^\.(md|py|sh|csv|tsv|json|ya?ml|txt|docx|xlsx|html|png|jpe?g)\b")

#: Hyphenated compounds that look like a slug but are not one.
#: The list is explicit and deliberately finite. It is not a heuristic and is
#: not meant to generalise; it grows only by hand.
PROSE_STOPWORDS = frozenset({
    "follow-up", "follow-ups", "nice-to-have", "nice-to-haves", "must-have", "must-haves",
    "no-cure-no-pay", "human-in-the-loop", "day-to-day", "end-to-end", "up-to-date",
    "self-aware", "low-pressure", "high-acceptance", "well-defined", "so-called",
    "e-mail", "read-only", "copy-paste", "one-off", "in-house", "long-form",
    "lead-gen", "opt-out", "sales-navigator", "case-by-case", "step-by-step",
})

#: ADR 0001, E010 — patterns that evidence a defined routing path.
#: The list is contractual; extending it needs the repository owner's approval.
TRIGGER_PATTERNS: Tuple[Tuple[str, "re.Pattern[str]"], ...] = (
    ("use-when",    re.compile(r"\buse (?:this )?(?:when|whenever|for)\b", re.I)),
    ("trigger-on",  re.compile(r"\btrigger(?:s)? on\b", re.I)),
    ("whenever",    re.compile(r"\bwhenever\b", re.I)),
    ("apply-to",    re.compile(r"\bapply (?:this )?to\b", re.I)),
    ("uzyj-gdy",    re.compile(r"\bu[żz]yj(?:\s+\w+){0,2}\s+gdy\b", re.I)),
)
# Deliberately excludes bare Polish "używaj" and "wywołaj": both usually mean an
# execution instruction, not skill routing. Extending this list requires a
# measurement on a real corpus and the repository owner's approval.

_UNIT_ALIASES = {
    "word": "words", "words": "words", "słów": "words", "slow": "words",
    "słowa": "words", "slowa": "words", "słowo": "words",
    "char": "chars", "chars": "chars", "character": "chars", "characters": "chars",
    "znak": "chars", "znaków": "chars", "znakow": "chars",
    "page": "pages", "pages": "pages", "stron": "pages", "strony": "pages", "strona": "pages",
    "second": "seconds", "seconds": "seconds", "sekund": "seconds", "sekundy": "seconds",
    "minute": "minutes", "minutes": "minutes", "minut": "minutes", "minuty": "minutes",
}
_UNIT_ALT = "|".join(sorted(_UNIT_ALIASES, key=len, reverse=True))
_NUM = r"\d+(?:[.,]\d+)?"

_C_SCORE = re.compile(rf"({_NUM})\s*/\s*10\b")
_C_RANGE = re.compile(rf"({_NUM})\s*(?:-|–|—|to|do)\s*({_NUM})\s*({_UNIT_ALT})\b", re.I)
_C_MAX = re.compile(
    rf"\b(?:max|maksymalnie|maximum|no longer than|at most|under|do)\s+({_NUM})\s*({_UNIT_ALT})\b", re.I)
_C_MIN = re.compile(
    rf"\b(?:at least|minimum|min|co najmniej)\s+({_NUM})\s*({_UNIT_ALT})\b", re.I)
_C_POINT = re.compile(rf"(?<![\w-])({_NUM})\s*({_UNIT_ALT})\b", re.I)

_CONSTRAINT_TAG = re.compile(r"<!--\s*constraint:\s*([A-Za-z0-9_.\-]+)\s*-->")
_IGNORE_TAG = re.compile(
    r"<!--\s*lint-ignore:\s*([A-Z]\d{3}(?:\s*,\s*[A-Z]\d{3})*)\s*(?:[-—:]\s*(.*?))?-->")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s{0,3}(```+|~~~+)")
_QUOTED_RE = re.compile(r"[\"“„]([^\"”\n]{2,80})[\"”]")


# --------------------------------------------------------------------------
# Model
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Section:
    """A heading and its span. Lines are 1-based; `line_end` is inclusive."""
    heading: str
    level: int
    line_start: int
    line_end: int


@dataclass(frozen=True)
class Ref:
    """A reference to another skill.

    kind="declared" — an entry from frontmatter `uses:`. This is the source of
                      truth for the dependency graph (ADR 0001 D2).
    kind="prose"    — a slug-shaped token in the body. Supporting evidence only;
                      on its own it is not a dependency.
    """
    target: str
    kind: str
    line: int
    section: Optional[str] = None
    in_code: bool = False          # the token sat inside backticks
    resolves: bool = False         # the target exists in this repository

    @property
    def sort_key(self) -> Tuple[int, str, str]:
        return (self.line, self.kind, self.target)


@dataclass(frozen=True)
class Resource:
    path: str
    line: int
    exists: bool


@dataclass(frozen=True)
class Constraint:
    """A numeric constraint found in the body.

    `param` is set if and only if a `<!-- constraint: name -->` tag precedes the
    value. `param=None` means untagged — the rule layer treats the two cases
    differently.

    The value (`lo`, `hi`) comes ONLY from SKILL.md. The catalog holds no
    canonical values (ADR 0001 D3).
    """
    param: Optional[str]
    raw: str
    lo: Optional[float]
    hi: Optional[float]
    unit: Optional[str]
    line: int
    section: Optional[str] = None


@dataclass(frozen=True)
class Trigger:
    """Evidence of a defined routing path, taken from `description`.

    kind="quoted"  — a quoted trigger phrase.
    kind="pattern" — a recognised trigger pattern (TRIGGER_PATTERNS).
    """
    text: str
    kind: str
    line: int


@dataclass(frozen=True)
class Ignore:
    """A `<!-- lint-ignore: CODE — reason -->` directive and its block scope."""
    codes: Tuple[str, ...]
    reason: str
    line: int
    block_end: int
    section: Optional[str] = None


@dataclass(frozen=True)
class CatalogEntry:
    """A parameter catalog entry. Deliberately has NO field for a value."""
    name: str
    unit: Optional[str] = None
    note: Optional[str] = None


@dataclass(frozen=True)
class Skill:
    slug: str
    path: str
    dir: str
    name: Optional[str]
    description: Optional[str]
    kind: Optional[str]
    uses: Tuple[str, ...]
    refs: Tuple[Ref, ...]
    resources: Tuple[Resource, ...]
    constraints: Tuple[Constraint, ...]
    triggers: Tuple[Trigger, ...]
    sections: Tuple[Section, ...]
    ignores: Tuple[Ignore, ...]
    frontmatter: Dict[str, str]
    body_start_line: int
    resource_files: Tuple[str, ...]
    raw: str = field(repr=False, default="")

    @property
    def declared_refs(self) -> Tuple[Ref, ...]:
        return tuple(r for r in self.refs if r.kind == "declared")

    @property
    def prose_refs(self) -> Tuple[Ref, ...]:
        return tuple(r for r in self.refs if r.kind == "prose")


@dataclass(frozen=True)
class Repo:
    root: str
    skills: Dict[str, Skill]
    by_name: Dict[str, str]
    graph: Dict[str, Tuple[str, ...]]
    catalog: Dict[str, CatalogEntry]

    def ordered(self) -> List[Skill]:
        """Skills in deterministic order (by slug)."""
        return [self.skills[s] for s in sorted(self.skills)]


# --------------------------------------------------------------------------
# Extractors — each takes text and returns facts, never a judgement
# --------------------------------------------------------------------------

def fenced_ranges(text: str) -> Tuple[Tuple[int, int], ...]:
    """Line spans (1-based, inclusive) occupied by ```/~~~ fenced blocks."""
    out: List[Tuple[int, int]] = []
    fence: Optional[str] = None
    start = 0
    for i, line in enumerate(text.split("\n"), start=1):
        m = _FENCE_RE.match(line)
        if not m:
            continue
        tok = m.group(1)[0]
        if fence is None:
            fence, start = tok, i
        elif tok == fence:
            out.append((start, i))
            fence = None
    if fence is not None:
        out.append((start, text.count("\n") + 1))
    return tuple(out)


def _in_ranges(line: int, ranges: Sequence[Tuple[int, int]]) -> bool:
    return any(a <= line <= b for a, b in ranges)


def parse_frontmatter(text: str) -> Tuple[Dict[str, object], int]:
    """Returns (fields, first body line number after the frontmatter).

    Handles scalars, folded blocks (`>`, `>-`, `|`), inline lists `[a, b]` and
    dash lists. Deliberately not a full YAML parser — the set of fields is
    closed by ADR 0001 E005.
    """
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, 1
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() in ("---", "..."):
            end = i
            break
    if end is None:
        return {}, 1

    data: Dict[str, object] = {}
    key: Optional[str] = None
    folded = False
    for raw in lines[1:end]:
        if not raw.strip():
            continue
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", raw)
        if m and not raw.startswith((" ", "\t")):
            key = m.group(1)
            val = m.group(2).strip()
            if val.startswith("[") and val.endswith("]"):
                data[key] = [x.strip().strip("\"'") for x in val[1:-1].split(",") if x.strip()]
                folded = False
            elif val in (">", ">-", ">+", "|", "|-", "|+"):
                data[key] = ""
                folded = True
            elif val == "":
                data[key] = []
                folded = False
            else:
                data[key] = _unquote(val)
                folded = False
            continue
        item = re.match(r"^\s*-\s+(.*)$", raw)
        if item and key is not None and not folded:
            cur = data.get(key)
            if not isinstance(cur, list):
                cur = [] if cur in ("", None) else [cur]
            cur.append(_unquote(item.group(1).strip()))
            data[key] = cur
            continue
        if key is not None and isinstance(data.get(key), str):
            sep = " " if data[key] else ""
            data[key] = f"{data[key]}{sep}{raw.strip()}"
    return data, end + 2


def _unquote(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    return v


def extract_sections(text: str) -> Tuple[Section, ...]:
    fences = fenced_ranges(text)
    lines = text.split("\n")
    heads: List[Tuple[int, int, str]] = []
    for i, line in enumerate(lines, start=1):
        if _in_ranges(i, fences):
            continue
        m = _HEADING_RE.match(line)
        if m:
            heads.append((i, len(m.group(1)), m.group(2).strip()))
    out: List[Section] = []
    for idx, (ln, lvl, head) in enumerate(heads):
        end = heads[idx + 1][0] - 1 if idx + 1 < len(heads) else len(lines)
        out.append(Section(heading=head, level=lvl, line_start=ln, line_end=end))
    return tuple(out)


def section_of(line: int, sections: Sequence[Section]) -> Optional[str]:
    """The deepest heading covering this line, or None (e.g. frontmatter)."""
    best: Optional[Section] = None
    for s in sections:
        if s.line_start <= line <= s.line_end:
            if best is None or s.level >= best.level:
                best = s
    return best.heading if best else None


def extract_uses(fm: Dict[str, object]) -> Tuple[str, ...]:
    """Declared dependencies. Input order preserved, duplicates removed."""
    raw = fm.get("uses")
    if raw is None:
        return ()
    items = raw if isinstance(raw, list) else [raw]
    out: List[str] = []
    for it in items:
        s = str(it).strip().strip("\"'")
        if s and s not in out:
            out.append(s)
    return tuple(out)


def extract_triggers(description: Optional[str], line: int = 1) -> Tuple[Trigger, ...]:
    """Routing evidence taken from `description`.

    ADR 0001, E010: description length is NOT a signal and is never measured here.
    """
    if not description:
        return ()
    out: List[Trigger] = []
    seen = set()
    for m in _QUOTED_RE.finditer(description):
        t = m.group(1).strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(Trigger(text=t, kind="quoted", line=line))
    for pname, rx in TRIGGER_PATTERNS:
        if rx.search(description):
            out.append(Trigger(text=pname, kind="pattern", line=line))
    return tuple(out)


def extract_resources(text: str, skill_dir: str) -> Tuple[Resource, ...]:
    """Resource paths together with whether the file exists.

    Scans the WHOLE text, code blocks included — `python scripts/x.py` inside a
    bash block is a genuine reference to a resource.
    """
    pat = re.compile(
        r"(?<![\w-])((?:[\w.-]+/)?(?:" + "|".join(RESOURCE_DIRS) +
        r")/[\w.()\-]+\.(?:md|py|sh|csv|tsv|json|ya?ml|txt|docx|xlsx))")
    out: List[Resource] = []
    seen = set()
    for m in pat.finditer(text):
        p = m.group(1)
        line = text.count("\n", 0, m.start()) + 1
        if (p, line) in seen:
            continue
        seen.add((p, line))
        candidates = [p]
        if p.count("/") > 1 and not p.startswith(RESOURCE_DIRS):
            candidates.append(p.split("/", 1)[1])
        exists = any(os.path.isfile(os.path.join(skill_dir, c)) for c in candidates)
        out.append(Resource(path=p, line=line, exists=exists))
    return tuple(sorted(out, key=lambda r: (r.line, r.path)))


def _match_value(chunk: str) -> Optional[Tuple[Optional[float], Optional[float], str, str]]:
    """The first numeric value in READING ORDER, not in regex order.

    Without this, "Max 2 pages, hard limit (aim ~700-800 words)" would bind a tag
    to the word range instead of the page limit.
    """
    hits = []
    for rx, shape in ((_C_SCORE, "score"), (_C_RANGE, "range"),
                      (_C_MAX, "max"), (_C_MIN, "min"), (_C_POINT, "point")):
        m = rx.search(chunk)
        if m:
            hits.append((m.start(), len(shape), m, shape))
    for _pos, _pri, m, shape in sorted(hits, key=lambda h: (h[0], h[1])):
        g = m.groups()
        num = lambda s: float(str(s).replace(",", "."))
        if shape == "score":
            return num(g[0]), num(g[0]), "score", m.group(0).strip()
        unit = _UNIT_ALIASES.get(g[-1].lower(), g[-1].lower())
        if shape == "range":
            return num(g[0]), num(g[1]), unit, m.group(0).strip()
        if shape == "max":
            return None, num(g[0]), unit, m.group(0).strip()
        if shape == "min":
            return num(g[0]), None, unit, m.group(0).strip()
        return num(g[0]), num(g[0]), unit, m.group(0).strip()
    return None


def extract_constraints(text: str, sections: Sequence[Section] = (),
                        body_start_line: int = 1) -> Tuple[Constraint, ...]:
    """Numeric constraints: tagged (`param`) and untagged (`param=None`).

    A `<!-- constraint: name -->` tag binds to the first numeric value found from
    its own line to the end of the block (the next blank line).

    Frontmatter is out of scope, exactly as it is for prose references. An HTML
    comment cannot sit inside a YAML block, so a number in `description` would be
    permanently untaggable and would raise a WARN nobody could ever fix.
    """
    lines = text.split("\n")
    fences = fenced_ranges(text)
    tagged: Dict[int, str] = {}
    for i, line in enumerate(lines, start=1):
        m = _CONSTRAINT_TAG.search(line)
        if m:
            j = i
            while j < len(lines) and (j == i or lines[j - 1].strip()):
                j += 1
                if j <= len(lines) and lines[j - 1].strip() and _match_value(lines[j - 1]):
                    tagged[j] = m.group(1)
                    break

    out: List[Constraint] = []
    consumed: set = set()          # a tag binds to the FIRST value on its line
    for i, line in enumerate(lines, start=1):
        if i < body_start_line or _in_ranges(i, fences) or _CONSTRAINT_TAG.search(line):
            continue
        rest = line
        guard = 0
        while rest.strip() and guard < 8:
            guard += 1
            hit = _match_value(rest)
            if not hit:
                break
            lo, hi, unit, raw = hit
            param = tagged.get(i) if i not in consumed else None
            consumed.add(i)
            out.append(Constraint(param=param, raw=raw, lo=lo, hi=hi, unit=unit,
                                  line=i, section=section_of(i, sections)))
            idx = rest.find(raw)
            rest = rest[idx + len(raw):] if idx >= 0 else ""
    return tuple(out)


def extract_prose_refs(text: str, known_slugs: Sequence[str],
                       sections: Sequence[Section] = (),
                       body_start_line: int = 1) -> Tuple[Ref, ...]:
    """Candidate skill references found in the body.

    A candidate is formally defined as a token that (ADR 0001, E001):
      1. matches SLUG_RE and sits outside a ``` fenced block;
      2. contains at least one letter — `150-200` is a range, not a slug;
      3. is not part of a path and not a filename;
      4. is not in PROSE_STOPWORDS;
      5. if single-word (no hyphen), resolves to an existing skill. An
         unresolvable single word is indistinguishable from ordinary prose and is
         deliberately not reported.

    Tokens containing an underscore (`javascript_tool`) fail SLUG_RE outright, so
    no tool allowlist is needed anywhere.
    """
    known = set(known_slugs)
    fences = fenced_ranges(text)
    code_spans = [(m.start(), m.end()) for m in re.finditer(r"`[^`\n]+`", text)]
    out: List[Ref] = []
    seen = set()
    for m in _SLUG_TOKEN_RE.finditer(text):
        tok = m.group(1)
        line = text.count("\n", 0, m.start()) + 1
        if line < body_start_line or _in_ranges(line, fences):
            continue
        if not _HAS_LETTER_RE.search(tok):
            continue
        if _FILE_EXT_RE.match(text[m.end():m.end() + 8]):
            continue
        if tok in PROSE_STOPWORDS:
            continue
        if "-" not in tok and tok not in known:
            continue
        if (tok, line) in seen:
            continue
        seen.add((tok, line))
        in_code = any(a < m.start() and m.end() <= b for a, b in code_spans)
        out.append(Ref(target=tok, kind="prose", line=line,
                       section=section_of(line, sections),
                       in_code=in_code, resolves=tok in known))
    return tuple(sorted(out, key=lambda r: r.sort_key))


def extract_ignores(text: str, sections: Sequence[Section] = ()) -> Tuple[Ignore, ...]:
    lines = text.split("\n")
    out: List[Ignore] = []
    for i, line in enumerate(lines, start=1):
        m = _IGNORE_TAG.search(line)
        if not m:
            continue
        codes = tuple(sorted({c.strip() for c in m.group(1).split(",")}))
        j = i
        while j < len(lines) and lines[j].strip():
            j += 1
        out.append(Ignore(codes=codes, reason=(m.group(2) or "").strip(),
                          line=i, block_end=j, section=section_of(i, sections)))
    return tuple(out)


# --------------------------------------------------------------------------
# Parameter catalog
# --------------------------------------------------------------------------

def load_catalog(path: str) -> Dict[str, CatalogEntry]:
    """Parses constraints.yml. Deliberately without PyYAML — zero dependencies.

    Rejects any entry carrying a `value` field: the catalog holds no canonical
    values (ADR 0001 D3), so such a file contradicts the contract.
    """
    if not os.path.isfile(path):
        return {}
    out: Dict[str, CatalogEntry] = {}
    name: Optional[str] = None
    fields: Dict[str, str] = {}

    def flush() -> None:
        if name:
            if "value" in fields:
                raise ValueError(
                    f"constraints.yml: '{name}' carries a 'value' field. The catalog "
                    f"defines names and units only; values belong in SKILL.md (ADR 0001 D3).")
            out[name] = CatalogEntry(name=name, unit=fields.get("unit"), note=fields.get("note"))

    for raw in open(path, encoding="utf-8"):
        line = raw.split("#", 1)[0].rstrip() if not raw.strip().startswith("#") else ""
        if not line.strip():
            continue
        m = re.match(r"^([A-Za-z0-9_.\-]+):\s*(.*)$", line)
        if m:
            flush()
            name, fields = m.group(1), {}
            inline = m.group(2).strip()
            if inline.startswith("{") and inline.endswith("}"):
                for part in re.findall(r"(\w+)\s*:\s*(\"[^\"]*\"|'[^']*'|[^,}]+)", inline):
                    fields[part[0]] = _unquote(part[1].strip())
            continue
        sub = re.match(r"^\s+([A-Za-z0-9_]+):\s*(.*)$", line)
        if sub and name:
            fields[sub.group(1)] = _unquote(sub.group(2).strip())
    flush()
    return out


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------

def load_skill(skill_dir: str, root: str, known_slugs: Sequence[str] = ()) -> Skill:
    path = os.path.join(skill_dir, "SKILL.md")
    raw = open(path, encoding="utf-8", errors="replace").read()
    fm, body_start = parse_frontmatter(raw)
    sections = extract_sections(raw)
    uses = extract_uses(fm)
    known = set(known_slugs)

    desc = fm.get("description")
    desc = desc if isinstance(desc, str) else (" ".join(desc) if isinstance(desc, list) else None)
    nm = fm.get("name")
    nm = nm if isinstance(nm, str) else None
    kd = fm.get("kind")
    kd = kd if isinstance(kd, str) else None

    declared = tuple(
        Ref(target=u, kind="declared", line=1, section=None, in_code=False, resolves=u in known)
        for u in uses)
    prose = extract_prose_refs(raw, known_slugs, sections, body_start)

    files: List[str] = []
    for d, dirs, fs in os.walk(skill_dir):
        dirs.sort()
        for f in sorted(fs):
            if f != "SKILL.md":
                files.append(os.path.relpath(os.path.join(d, f), skill_dir))

    return Skill(
        slug=os.path.basename(os.path.normpath(skill_dir)),
        path=os.path.relpath(path, root),
        dir=skill_dir,
        name=nm,
        description=desc,
        kind=kd,
        uses=uses,
        refs=tuple(sorted(declared + prose, key=lambda r: r.sort_key)),
        resources=extract_resources(raw, skill_dir),
        constraints=extract_constraints(raw, sections, body_start),
        triggers=extract_triggers(desc),
        sections=sections,
        ignores=extract_ignores(raw, sections),
        frontmatter={k: v for k, v in fm.items() if isinstance(v, str)},
        body_start_line=body_start,
        resource_files=tuple(sorted(files)),
        raw=raw,
    )


def _skill_dirs(root: str) -> List[str]:
    """Skill directories in deterministic order, independent of os.walk."""
    found: List[str] = []
    for d, dirs, files in os.walk(root):
        dirs.sort()
        if "SKILL.md" in files:
            found.append(d)
    return sorted(found)


def load_repo(root: str, catalog_path: Optional[str] = None) -> Repo:
    """Two passes: slugs first (so references can resolve), then everything else."""
    dirs = _skill_dirs(root)
    slugs = sorted(os.path.basename(os.path.normpath(d)) for d in dirs)

    names: Dict[str, str] = {}
    for d in dirs:
        fm, _ = parse_frontmatter(open(os.path.join(d, "SKILL.md"),
                                       encoding="utf-8", errors="replace").read())
        n = fm.get("name")
        if isinstance(n, str) and n:
            names[n] = os.path.basename(os.path.normpath(d))
    known = sorted(set(slugs) | set(names))

    skills: Dict[str, Skill] = {}
    for d in dirs:
        s = load_skill(d, root, known)
        skills[s.slug] = s

    graph = {slug: skills[slug].uses for slug in sorted(skills)}
    cat_path = catalog_path or os.path.join(root, "constraints.yml")
    return Repo(root=root, skills=skills, by_name=names, graph=graph,
                catalog=load_catalog(cat_path))


if __name__ == "__main__":  # pragma: no cover
    import sys
    r = load_repo(sys.argv[1] if len(sys.argv) > 1 else ".")
    for s in r.ordered():
        print(f"{s.slug}: uses={list(s.uses)} prose_refs="
              f"{sorted({x.target for x in s.prose_refs})} "
              f"constraints={[(c.param, c.raw) for c in s.constraints]} "
              f"triggers={len(s.triggers)} sections={len(s.sections)}")
