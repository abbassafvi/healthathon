# The trained reader

A document agent backed by a model trained on the deploying hospital's own
pages, instead of a hosted general model. Scaffolding only at the time of
writing: the interface, the labelling contract and the split are built and
tested, the model is not.

Read `AGENTS.md` first. Nothing here overrides section 1.

## Why it drops in cleanly

The reading pipeline talks to its reader through one interface,
`DocumentAgent` in `api/src/healthathon/uploads/agent.py`. It has a single
method. Four implementations already sit behind it, so a fifth is a class, a
factory branch and tests.

Everything downstream is agnostic to which reader produced a
`DocumentReading`: the five checks, the confidence score, the provenance
write, the confirm queue and the patient-facing document view. None of them
change.

## Turning it on

```
HEALTHATHON_AGENT_PROVIDER=trained
HEALTHATHON_TRAINED_MODEL_PATH=/path/to/bundle
HEALTHATHON_TRAINED_CERTAINTY_FLOOR=0.5
```

With the provider set and no bundle path, the reader refuses every page and
the upload fails with the page stored. It does not fall back to a hosted
model, even when `HEALTHATHON_AGENT_API_KEY` would work. A page read by
something other than what configuration named must not be mistaken for a page
read by the thing it named.

Loading a bundle is not built. `build_trained_agent` raises
`NotImplementedError` when a path is set.

## Two properties worth keeping

**Grounding is by construction.** `TrainedDocumentAgent` predicts one region
at a time and files each reading against that region's index, so a reading it
returns always has somewhere on the page to point at.
`core.extracted_value.provenance_id` is `NOT NULL`, and `drop_ungrounded`
exists because a hosted model asked to cite a region can cite one that does
not exist. This reader cannot make that mistake. A future version that reads
the whole page at once gives that up, and should not.

**The model's certainty is not the confidence score.** `checks.confidence` is
built from the five deterministic checks and never from what the reader said
about itself. The predictor's `certainty` decides one thing: whether this
agent commits to a region or sends it to a person unread.

## The re-read check, before you deploy this

`HEALTHATHON_AGENT_READS` defaults to 3. The pipeline reads a page three
times and `checks.reread_agreement` compares the answers; a reading that
changes between passes goes to a clinician.

A trained model is deterministic. Three passes return the same answer, the
check passes for free, and it hands its full weight to the confidence score
without having tested anything. More values then clear
`HEALTHATHON_CONFIDENCE_THRESHOLD` and land in the record with nobody
looking, while every unit test stays green.

Set `HEALTHATHON_AGENT_READS=1` and settle what replaces that check against a
gold set before this runs anywhere near a patient. It is a decision for a
person holding measured numbers, not a default.

## The labelling contract

`api/src/healthathon/training/dataset.py` defines what one labelled region
is. `tests/test_training_dataset.py` is its specification: if a test there
changes, labelling already done may no longer be valid.

Six labels: `regimen_line`, `lab_value`, `requested_test`, `advice`,
`nothing`, `unreadable`. The last two are different answers. A region holding
no clinical content is not the same as one that defeated a person, and
collapsing them teaches a model to answer where a person would not.

Every example carries the region it came from and a salted digest of its
page. The digest is what splits group by. `training/splits.py` splits whole
pages, never regions, because two lines of one prescription are the same
handwriting and the same scan: a split that separates them measures how well
the model memorised that page.

No example carries a patient identifier, a name or a date of birth, and no
real patient data enters this repository at any stage, fixtures included.

## What is missing

- The de-identification pass that produces crops fit to leave the hospital
- The labelling tool
- Bundle loading, and the training run that produces one
- The gold set, and the threshold work that depends on it
