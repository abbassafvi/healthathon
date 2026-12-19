@AGENTS.md

# Quick reference

Read `AGENTS.md` in full before working in this repository. The points below
are the ones most often skipped.

## How to work: one increment at a time

Plan the increment. Build the increment. Test the increment. Then the next
one. Do not batch, and do not run ahead of what has been proved.

An increment is one logical change that can be tested on its own. If
describing it needs the word "and", it is probably two.

**Plan.** Before writing code, say what the increment is and how it will be
shown to work. If you cannot say how it will be tested, you do not yet
understand it well enough to build it.

**Build.** Only that increment. Something you notice along the way goes on a
list, not into this change.

**Test.** Run the tests for what you changed, the type check and the lint,
and read the output rather than the exit code. A new behaviour without a test
that fails when you break it is not finished.

**Then report, and only then move on.** Say what you ran and what it said. An
increment is not done because the code is written; it is done when it is
green and you have looked at the green.

Three rules learned the hard way:

- **One test run at a time.** Two `pytest` sessions share `healthathon_test`
  and produce failures that are not real. If a run looks wrong, check nothing
  else is running before believing it, and before reporting it.
- **Never report a result that predates the code it is meant to cover.** A
  suite that passed before the last three files existed says nothing about
  them. Re-run it.
- **Say what you did not run.** A skipped step reported as green is worse
  than a failure, because it is believed.

## Before you commit

```
<unit tests>      the tests for what you changed
<type check>
<lint>
<schema lint>     only if you touched db/
```

All green, or you do not commit. On a pull request, the full regression suite
runs, not just the changed area.

## Never

- Add a diagnosis, treatment suggestion, clinical risk score, reference range
  or target
- Return anything interpretive to the patient: no chart, no average, no trend,
  no colour that encodes good or bad
- Weaken or delete `audit.schema_guardrail_violations` to make a feature fit
- Write an `extracted_value` without its `provenance_id`
- Commit a prescription photograph, a crop, a gold set annotation, a credential
  or a `.env` file
- Commit straight to `main`
- Use an em dash or an en dash, anywhere, including inside generated images,
  diagrams and SVGs

## Frontend

`/impeccable` first, before hand-writing components. `/impeccable critique` and
`/impeccable audit` before a frontend pull request.

## Writing

Short declarative sentences. Active voice. Concrete nouns. No padding openers,
no inflated register, no rule-of-three padding, no empty summary paragraphs, no
decorative emoji. If a sentence survives deleting a word, delete the word.
