"""
What one labelled region looks like, and how a set of them is read.

This is the contract annotation works to. It exists before any model
does, because the labelling is the long pole and it cannot start until
the shape of a label is settled. A model trained against a different
shape is a model that cannot be dropped into the reading pipeline.

Three rules the shape enforces, each for a reason the pipeline already
depends on:

- Every example names the region it came from. A reader that cannot say
  which part of the page a value was read from cannot fill
  `core.extracted_value.provenance_id`, which is NOT NULL, so a value it
  produced could never be written. Grounding is not a nicety here.
- "Nothing to read" and "I cannot read this" are different labels. The
  first is a region holding no clinical content. The second is a region
  a person could not transcribe, which is the honest outcome for bad
  handwriting and has to stay distinguishable from an empty one, or the
  model learns to answer confidently where a person would not.
- A page is identified by a salted digest, never by its document id. A
  split that puts two regions of one prescription on opposite sides of
  the train and test line leaks, and measuring against a leaked split
  tells you nothing. Grouping needs an identifier; it does not need the
  patient's.

No example carries a patient identifier, a name, or a date of birth.
The label is what the region says clinically, and nothing else.
"""

import hashlib
import json
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from healthathon.uploads.agent import DocType

# What a region was found to hold. `nothing` and `unreadable` are both
# real answers: see the module docstring.
LabelKind = Literal[
    "regimen_line",
    "lab_value",
    "requested_test",
    "advice",
    "nothing",
    "unreadable",
]

LABEL_KINDS: tuple[LabelKind, ...] = (
    "regimen_line",
    "lab_value",
    "requested_test",
    "advice",
    "nothing",
    "unreadable",
)

# Which fields each kind must carry, and which it may. Checked on read so
# a half-filled export fails at the door rather than during training.
_REQUIRED: dict[LabelKind, tuple[str, ...]] = {
    "regimen_line": ("drug_text", "dose_text"),
    "lab_value": ("analyte_code", "value_text"),
    "requested_test": ("analyte_code",),
    "advice": ("text",),
    "nothing": (),
    "unreadable": (),
}

_OPTIONAL: dict[LabelKind, tuple[str, ...]] = {
    "regimen_line": ("schedule_text",),
    "lab_value": ("unit_text",),
    "requested_test": (),
    "advice": (),
    "nothing": (),
    "unreadable": (),
}


class DatasetError(ValueError):
    """An example that cannot be trained on, with the line that caused it."""


@dataclass(frozen=True)
class Region:
    """Where on the page this was cut from, normalised to the page."""

    x: float
    y: float
    w: float
    h: float

    def __post_init__(self) -> None:
        for name in ("x", "y", "w", "h"):
            value = getattr(self, name)
            if not 0.0 <= value <= 1.0:
                raise DatasetError(f"region {name} is {value}, outside the page")
        if self.w <= 0 or self.h <= 0:
            raise DatasetError("a region with no area holds nothing to read")


@dataclass(frozen=True)
class Example:
    """
    One region of one page, and what a person read in it.

    `page_group` is what a split is grouped by. Build it with
    `page_group()` rather than by hand, so no document id reaches the
    file.
    """

    crop_key: str
    doc_type: DocType
    region: Region
    kind: LabelKind
    page_group: str
    annotator: str
    fields: dict[str, str]

    def __post_init__(self) -> None:
        if self.kind not in LABEL_KINDS:
            raise DatasetError(f"{self.kind!r} is not a label this pipeline knows")
        missing = [f for f in _REQUIRED[self.kind] if not self.fields.get(f, "").strip()]
        if missing:
            raise DatasetError(f"a {self.kind} needs {', '.join(missing)}")
        allowed = set(_REQUIRED[self.kind]) | set(_OPTIONAL[self.kind])
        extra = sorted(set(self.fields) - allowed)
        if extra:
            raise DatasetError(f"a {self.kind} has no field {', '.join(extra)}")
        if not self.crop_key.strip():
            raise DatasetError("an example with no crop names no region")
        if not self.annotator.strip():
            raise DatasetError("an example with no annotator cannot be measured for agreement")


def page_group(document_id: str, salt: str) -> str:
    """
    A stable grouping key for one page that is not its document id.

    The salt stays out of the dataset file. Without it the digest cannot
    be walked back to the document it came from, and with the same salt
    two exports group the same way.
    """
    if not salt:
        raise DatasetError("a page group needs a salt, or the digest is reversible by guessing")
    return hashlib.sha256(f"{salt}:{document_id}".encode()).hexdigest()[:16]


def _example(raw: dict[str, Any], line_no: int) -> Example:
    try:
        region = Region(**raw["region"])
        return Example(
            crop_key=raw["crop_key"],
            doc_type=raw["doc_type"],
            region=region,
            kind=raw["kind"],
            page_group=raw["page_group"],
            annotator=raw["annotator"],
            fields={k: str(v) for k, v in (raw.get("fields") or {}).items() if v is not None},
        )
    except DatasetError as exc:
        raise DatasetError(f"line {line_no}: {exc}") from exc
    except (KeyError, TypeError) as exc:
        raise DatasetError(f"line {line_no}: {exc}") from exc


def read_jsonl(path: Path) -> Iterator[Example]:
    """
    One example per line. Validated as it is read, so a bad export stops
    on the line that is wrong rather than failing later as a tensor
    shape nobody can trace back.
    """
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                raise DatasetError(f"line {line_no}: {exc}") from exc
            yield _example(raw, line_no)


def write_jsonl(path: Path, examples: list[Example]) -> int:
    """Write a set out. Returns how many were written."""
    with path.open("w", encoding="utf-8") as handle:
        for example in examples:
            handle.write(json.dumps(asdict(example), ensure_ascii=False, sort_keys=True) + "\n")
    return len(examples)
