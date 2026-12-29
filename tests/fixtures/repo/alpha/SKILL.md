---
name: alpha
kind: skill
uses:
  - beta
  - gamma-writer
description: >
  Does the alpha thing. Use this when a recruiter asks for "the alpha thing",
  "alpha run" or "zrób alfę".
---

# Alpha

The process leans on `beta`, which is named here explicitly.

The second declared dependency deliberately appears nowhere in the body — and
that is not a defect, because `uses:` is the source of truth, not the prose.

Voice comes from `delta-helper`, which is neither declared nor present in the
repo — no namespace prefix, so E001 does not turn it into a FAIL.

By contrast `ggt-missing` carries a namespace prefix and does not exist: FAIL.

## Tools

We load `javascript_tool` and `browser_batch` in one ToolSearch call. These are
tool names, not skills. Same for `post_sourcing_candidates_to_ats`.

Ordinary compounds like follow-up, nice-to-have and human-in-the-loop are not
skills either.

## Resources

Read `references/manual.md` before starting. The report is built by
`scripts/missing_tool.py`, which does not exist.

```bash
# phantom-skill sits inside a code block and must not be counted
python scripts/missing_tool.py rows.json "out.xlsx"
```

## Parameters

<!-- constraint: outreach.dm.length -->
Short message: 60–80 words, one hook.

<!-- constraint: outreach.inmail.length -->
Longer InMail with the JD: 150-200 words, several hooks.

The pitch runs 90–120 seconds and carries no tag.
