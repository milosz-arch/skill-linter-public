# Tests

    python3 -m unittest discover -s tests -v

Three suites, three jobs:

| File | Guards |
|---|---|
| `test_skillmodel.py` | the extractors, and the ADR boundaries they must hold |
| `test_rules.py` | that each rule does what the contract says it does |
| `test_parity.py` | baseline independence and stable finding identities |

`fixtures/repo/` is a synthetic repository whose only job is to hit the
boundaries written into ADR 0001. It is not a copy of the real skills and should
not grow "for realism" — every file here defends one contractual clause:

| Fixture | What it defends |
|---|---|
| `alpha` | dash-list `uses:`; a declared dependency absent from the prose; a prose mention with no `uses:`; tool names; hyphenated compounds; fenced code; tagged and untagged constraints |
| `beta` | no `uses:`; quoted description; the `max N` form |
| `gamma-writer` | inline `uses: [a]`; the target `alpha` declares but never names |
| `quiet` | zero routing evidence despite a non-empty description (E010) |
| `validator` | a single-word slug; single words that are not slugs; a self-reference |
| `constraints.yml` | a catalog of names and units, with no canonical values |

The original historical regression corpus and its nine corpus-specific tests are kept in the private development repository. The public suite runs against the existing synthetic fixture only.
