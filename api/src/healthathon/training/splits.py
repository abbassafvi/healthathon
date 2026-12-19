"""
Dividing a labelled set into train, validation and test.

Split by page, never by region. Two lines of one prescription are the
same handwriting, the same pen and the same scan, so a split that puts
one in training and the other in test is measuring how well the model
remembers that page. The number it produces looks good and means
nothing.

The split is deterministic given the same salt, so two people on two
machines evaluate against the same test set without passing a file
around.
"""

import hashlib
from collections import Counter
from dataclasses import dataclass

from healthathon.training.dataset import DatasetError, Example

Part = str


@dataclass(frozen=True)
class Split:
    train: list[Example]
    validation: list[Example]
    test: list[Example]

    @property
    def sizes(self) -> dict[str, int]:
        return {
            "train": len(self.train),
            "validation": len(self.validation),
            "test": len(self.test),
        }


def _bucket(page_group: str, salt: str) -> float:
    """A page's fixed position in [0, 1), from its group and the salt."""
    digest = hashlib.sha256(f"{salt}:{page_group}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / float(1 << 64)


def split(
    examples: list[Example],
    salt: str,
    validation: float = 0.15,
    test: float = 0.15,
) -> Split:
    """
    Group by page, then send whole pages to each part.

    Proportions are of pages, not of examples, because pages are the unit
    being held out. The example counts that come back will not match the
    proportions exactly, and should not be made to.
    """
    if not salt:
        raise DatasetError("a split needs a salt, or it is not reproducible")
    if validation < 0 or test < 0 or validation + test >= 1:
        raise DatasetError("validation and test must leave something to train on")

    train: list[Example] = []
    val: list[Example] = []
    held: list[Example] = []
    for example in examples:
        position = _bucket(example.page_group, salt)
        if position < test:
            held.append(example)
        elif position < test + validation:
            val.append(example)
        else:
            train.append(example)
    return Split(train=train, validation=val, test=held)


def label_counts(examples: list[Example]) -> dict[str, int]:
    """How many of each label kind, for spotting a part with none of one."""
    return dict(Counter(e.kind for e in examples))


def drug_counts(examples: list[Example]) -> dict[str, int]:
    """
    How many examples per drug, lowercased.

    A classifier over a formulary is only as good as its thinnest class,
    and the thin ones are invisible in a total. Read this before
    training, not after.
    """
    return dict(
        Counter(
            e.fields["drug_text"].strip().lower()
            for e in examples
            if e.kind == "regimen_line" and e.fields.get("drug_text")
        )
    )


def thin_classes(examples: list[Example], minimum: int) -> list[tuple[str, int]]:
    """Drugs with fewer than `minimum` examples, fewest first."""
    counts = drug_counts(examples)
    return sorted(((d, n) for d, n in counts.items() if n < minimum), key=lambda p: p[1])
