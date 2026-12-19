"""
Who has labelled what, and what to hand out next.

Files, not a database. The tool runs beside the clinic rather than
inside it, and a person labelling crops should not need Postgres up.

Two rules shape everything here:

**Nobody sees another annotator's answer.** The whole reason for two
annotators is to measure how often they agree, and an agreement rate
between two people who saw each other's work measures nothing. So a
task hands out the crop and nothing else, ever.

**Nobody labels the same crop twice.** Not for honesty, but because a
person who has already decided will decide the same way again, and the
second answer would look like independent confirmation.
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from healthathon.labelling.ingest import Task, read_tasks
from healthathon.training.dataset import Example, LabelKind, Region, write_jsonl

LABELS = "labels.jsonl"

# How many independent annotators each crop needs before it is done.
# Two, so agreement can be measured. A third is for arbitration and is
# requested by hand rather than scheduled here.
WANTED = 2


@dataclass(frozen=True)
class Done:
    """One label, as recorded. Not shown to another annotator."""

    task_id: str
    annotator: str
    kind: LabelKind
    fields: dict[str, str]
    at: str
    # How long this crop took, in seconds. The only reason it is kept is
    # to turn the staffing estimate into a measured number.
    seconds: float


@dataclass(frozen=True)
class Progress:
    total: int
    labels: int
    complete: int
    remaining_for_me: int


class Store:
    """The task list and the labels beside it, on disk."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._tasks = {t.task_id: t for t in read_tasks(root)}
        self._done = self._read_done()

    def _read_done(self) -> list[Done]:
        path = self.root / LABELS
        if not path.exists():
            return []
        out = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.append(Done(**json.loads(line)))
        return out

    def _by_task(self) -> dict[str, list[Done]]:
        grouped: dict[str, list[Done]] = {}
        for done in self._done:
            grouped.setdefault(done.task_id, []).append(done)
        return grouped

    def next_for(self, annotator: str) -> Task | None:
        """
        The next crop this annotator has not seen.

        Pages are handed out in order rather than shuffled, because a
        person labelling one page at a time keeps its layout in mind and
        goes faster. The order is the order detected, which is reading
        order.
        """
        grouped = self._by_task()
        for task_id, task in self._tasks.items():
            labels = grouped.get(task_id, [])
            if len(labels) >= WANTED:
                continue
            if any(label.annotator == annotator for label in labels):
                continue
            return task
        return None

    def record(
        self,
        task_id: str,
        annotator: str,
        kind: LabelKind,
        fields: dict[str, str],
        seconds: float,
    ) -> Done:
        """
        Write one label down. Refuses a second answer from one person.

        The label is validated against the dataset contract before it is
        written, so a file of labels is a file that will train, rather
        than one that fails hours later during a run.
        """
        if task_id not in self._tasks:
            raise KeyError(f"no task {task_id}")
        if any(d.task_id == task_id and d.annotator == annotator for d in self._done):
            raise ValueError("this annotator has already labelled this crop")

        task = self._tasks[task_id]
        # Raises if the label is not one the pipeline can train on.
        Example(
            crop_key=task.crop_file,
            doc_type=task.doc_type,
            region=Region(task.x, task.y, task.w, task.h),
            kind=kind,
            page_group=task.page_digest,
            annotator=annotator,
            fields=fields,
        )

        done = Done(
            task_id=task_id,
            annotator=annotator,
            kind=kind,
            fields=fields,
            at=datetime.now(UTC).isoformat(timespec="seconds"),
            seconds=round(seconds, 1),
        )
        with (self.root / LABELS).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(done.__dict__, sort_keys=True) + "\n")
        self._done.append(done)
        return done

    def progress(self, annotator: str) -> Progress:
        grouped = self._by_task()
        complete = sum(1 for labels in grouped.values() if len(labels) >= WANTED)
        mine = sum(
            1
            for task_id in self._tasks
            if len(grouped.get(task_id, [])) < WANTED
            and not any(d.annotator == annotator for d in grouped.get(task_id, []))
        )
        return Progress(
            total=len(self._tasks),
            labels=len(self._done),
            complete=complete,
            remaining_for_me=mine,
        )

    def export(self, out: Path) -> int:
        """
        The labels both annotators agreed on, as a training set.

        A crop the two read differently is left out. It is not a
        training example until a third person settles it, and quietly
        picking one of the two answers would put a coin toss in the
        ground truth.
        """
        examples = []
        for task_id, labels in self._by_task().items():
            if len(labels) < WANTED:
                continue
            first = labels[0]
            if any(
                label.kind != first.kind or label.fields != first.fields for label in labels[1:]
            ):
                continue
            task = self._tasks[task_id]
            examples.append(
                Example(
                    crop_key=task.crop_file,
                    doc_type=task.doc_type,
                    region=Region(task.x, task.y, task.w, task.h),
                    kind=first.kind,
                    page_group=task.page_digest,
                    annotator=first.annotator,
                    fields=first.fields,
                )
            )
        return write_jsonl(out, examples)

    def disagreements(self) -> list[str]:
        """Crops the annotators read differently, for a third person."""
        out = []
        for task_id, labels in self._by_task().items():
            if len(labels) < WANTED:
                continue
            first = labels[0]
            if any(
                label.kind != first.kind or label.fields != first.fields for label in labels[1:]
            ):
                out.append(task_id)
        return out

    def agreement(self) -> float | None:
        """
        The share of fully labelled crops both read the same way.

        This is the ceiling on any model trained from this set. None
        while nothing is fully labelled.
        """
        complete = [labels for labels in self._by_task().values() if len(labels) >= WANTED]
        if not complete:
            return None
        return round(1 - len(self.disagreements()) / len(complete), 3)
