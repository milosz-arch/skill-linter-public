# Skill Linter

Static analysis for natural-language agent skills. It treats `SKILL.md` files as
source code and finds the failures that never throw an error — the ones a model
silently routes around at runtime.

Built after a 12-skill Claude repository, grown over five months, turned out to
contain six references to skills that do not exist, five broken resource paths,
a duplicated skill, and a length rule that made one skill fail another skill's
own validation.

## Why this exists

A broken import in Python raises `ModuleNotFoundError` before anything runs. A
broken reference in a `SKILL.md` raises nothing. The model reads
``defer to the `milosz-writing` skill``, finds no such skill, and improvises.
The output still looks fine. The instruction was simply never applied.

That is the whole class of bug this tool exists to catch: **prompt-as-code
defects with no runtime signal.**

## Checks

| Code | Severity | What it catches |
|---|---|---|
| `E001` | FAIL/WARN | Missing declared dependencies, unresolved namespaced references, and possible undeclared dependencies |
| `E002` | FAIL | Broken resource path — `references/`, `templates/`, `scripts/` files that do not exist |
| `E004` | FAIL/WARN | Trigger-phrase collision between skill descriptions — two skills competing for one intent |
| `E005` | FAIL/WARN | Frontmatter and slug defects, including name mismatches and overly long descriptions |
| `E006` | WARN | Orphaned resource — a file in `references/` no `SKILL.md` ever calls |
| `E008` | FAIL/WARN | Conflicting tagged parameter values; uncatalogued or untagged constraints are warnings |
| `E009` | FAIL | Duplicate or forked skill — two sources of truth for one job |
| `E010` | WARN | Weak evidence of well-defined routing in a skill description |

`E008` and `E009` are the two that matter most and the two a human reviewer
reliably misses: they are invisible unless you hold every file in your head at
once.

## Usage

```bash
python3 skill_linter.py tests/fixtures/repo/                     # human-readable report
python3 skill_linter.py tests/fixtures/repo/ --json out.json     # machine-readable, for CI
python3 skill_linter.py tests/fixtures/repo/ --baseline .lint-baseline.json   # label KNOWN / NEW
python3 skill_linter.py tests/fixtures/repo/ --write-baseline .lint-baseline.json
python3 -m unittest discover -s tests -v            # 75 public tests
```

Exit code `1` if any FAIL is present, `0` otherwise — drop it straight into CI. The synthetic example intentionally contains defects, so an exit code of `1` is expected.

**The baseline never hides anything.** It adds a `[KNOWN]` or `[NEW]` label and a
count to the header; every finding is still printed and the exit code ignores the
baseline entirely. A test asserts that no rule function so much as mentions it.

## Declaring dependencies and parameters

Two declarations carry the whole design.

`uses:` in the frontmatter is the **only** source of truth for the dependency
graph. A skill listed there is a dependency whether or not the prose ever names
it — the linter never asks you to write "use writing-skill" to satisfy a check.
A prose mention that is *not* declared is a WARN, never a failure.

```yaml
name: alpha
uses:
  - beta
  - gamma-writer
```

`constraints.yml` is a catalog of parameter **names and units**. It holds no
values: those live in `SKILL.md`, tagged in place.

```markdown
<!-- constraint: outreach.inmail.length -->
Roughly 150–200 words for message 1, tighter for message 2.
```

The tag binds to the first numeric value in reading order, on its own line.
Naming a parameter is itself the fix: a short DM and a long InMail stopped being
a contradiction the moment they became two names rather than one unnamed notion.

## Suppressing a finding

Some contradictions are deliberate. A short LinkedIn DM is 60–80 words; a
JD-attached InMail is 150–200. Both are correct, and a tool that forces you to
flatten them is worse than no tool.

Declare the exception where it lives:

```markdown
<!-- lint-ignore: E003, E008 — two deliberate registers: short DM vs longer InMail -->
- **Cold outreach / DM** — one concrete hook, ~60–80 words.
- **JD-attached InMail** — 150–200 words, several hooks.
```

The directive covers its own line and the rest of its block, up to the next
blank line. Suppressions are counted and reported separately, never hidden — a
run that suppresses 40 findings tells you something is wrong with the repo, not
with the linter.

## Human-in-the-loop by design

The linter **never edits a `SKILL.md`.** It reports, with file, line, evidence
and severity. Every fix is a decision presented to a human with options, because
almost every finding has more than one defensible resolution: a dead reference
to `icp-writer` might mean rename the reference, rename the skill, or write the
missing skill — and only the author knows which.

This is deliberate. Autofixing prompts is how a repository quietly drifts away
from what its author meant.

## What this repository contains

```
skill_linter.py            the tool
skillmodel.py              parsing and dependency model
tests/fixtures/repo/       synthetic skills with deliberate defects
tests/                     public regression tests
.github/workflows/         CI: tests and example lint report
```

## Gating CI on new findings only

The exit code is deliberately simple: `1` if any FAIL is present, `0` otherwise.
It never consults the baseline. That is what keeps the baseline honest — it can
label a finding, but it can never stop one from failing the build.

A repository with a legacy backlog usually wants a softer gate: block on *new*
failures, tolerate known ones while they are worked through. That policy belongs
to the consumer, not to the linter, and the JSON output already carries
everything needed for it — every finding has a stable `fid` and a
`KNOWN`/`NEW` status:

```bash
python3 skill_linter.py tests/fixtures/repo/ --baseline .lint-baseline.json --json report.json || true
python3 - <<'EOF'
import json, sys
findings = json.load(open("report.json"))["findings"]
new = [f for f in findings if f["severity"] == "FAIL" and f["status"] == "NEW"]
for f in new:
    print(f"NEW {f['code']} {f['skill']}:{f['line']} {f['message']}")
sys.exit(1 if new else 0)
EOF
```

Whoever writes those five lines owns the decision to let a known failure through,
and it is visible in their CI config rather than hidden behind a flag.

## Known limitations

- Trigger-collision detection is lexical, not semantic. Two skills that overlap
  in meaning but share no vocabulary will pass `E004`.
- `E008` recognises word, character, page and time ranges. Other units are
  not yet parsed.
- Concept matching for `E008` is line-scoped, so a parameter separated from its
  subject by a paragraph break is not correlated.
- **`E009` is O(n²) in the number of skills.** Every pair of skill bodies is
  compared. Cheap upper bounds from `difflib` skip most pairs early, but the pair
  count still grows quadratically: ~1.4s for 11 skills, comfortable to roughly 30,
  painful beyond that. A faster scheme (length bucketing, shingle hashing) is
  possible but must preserve E009's exact results — an earlier attempt using
  `autojunk=False` changed the matcher's behaviour relative to v1 and was
  reverted. Optimisation may never cost semantic equivalence.

These are limitations of static analysis, not a guarantee of correct agent behaviour. In particular, undeclared missing references are only flagged for the recognised namespaces (`ggt-`, `milosz-`); declared dependencies are checked independently. I would rather surface evidence a human can review than pretend the tool can understand every instruction semantically.
