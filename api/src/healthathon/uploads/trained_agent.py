"""
A document agent backed by a model trained on the deploying hospital's
own pages, rather than by a hosted general model.

It implements the same `DocumentAgent` protocol as the others, so
nothing downstream changes: the five checks, the confidence score, the
provenance write and the confirm queue all see the same
`DocumentReading` they see today. Which reader produced it is a
configuration choice and not a structural one.

Two things are deliberate and should survive any rewrite of the model
behind it:

**Grounding is by construction, not by trust.** Every reading is filed
against `crop.index` of the crop that was predicted, because this agent
predicts one region at a time. A hosted model is asked to cite a region
and can cite one that does not exist, which is why `drop_ungrounded`
exists. This agent cannot make that mistake, so a reading it returns
always has a region to point at.

**A model's own certainty does not become the confidence score.** The
score in `checks.confidence` is built from the five deterministic checks
and never from what the reader said about itself, because a reader's own
certainty cannot be audited. The predictor's `certainty` is used here
for one thing only: deciding whether this agent commits to a reading at
all, or sends the region to a person unread. Wiring it into the score
would change which values reach the record without a clinician, and that
is a decision for a person holding gold set numbers, not a default.

Off until a model bundle is configured. With none, it refuses to read,
the page is still stored, and nothing is invented.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from healthathon.training.dataset import LabelKind
from healthathon.uploads.agent import (
    Advice,
    Crop,
    DocType,
    DocumentReading,
    LabValue,
    RegimenLine,
    RequestedTest,
)
from healthathon.uploads.providers import ModelUnavailable


@dataclass(frozen=True)
class Prediction:
    """
    What the model made of one region.

    `certainty` is the model's own, 0 to 1. It gates whether this agent
    commits to the reading; it is not the confidence a clinician sees.
    """

    kind: LabelKind
    certainty: float
    fields: dict[str, str] = field(default_factory=dict)

    def text(self, name: str) -> str:
        return self.fields.get(name, "").strip()


class RegionPredictor(Protocol):
    """One region in, one prediction out. Never sees the patient's record."""

    name: str
    version: str

    def predict(self, doc_type: DocType, crop: Path) -> Prediction: ...


class NoModelPredictor:
    """
    Stands in when no bundle is configured. Reads nothing and says so,
    which is the honest outcome of having no model: the page is stored,
    every region reaches a person, and no value is guessed.
    """

    name = "untrained"
    version = "0"

    def predict(self, doc_type: DocType, crop: Path) -> Prediction:
        raise ModelUnavailable(
            "no trained reader is configured; set HEALTHATHON_TRAINED_MODEL_PATH"
        )


class TrainedDocumentAgent:
    """
    Reads each crop with a trained predictor and assembles the page.

    A region the model will not commit to is reported as unreadable
    rather than dropped, so it reaches a person with its crop. Silence
    and "I could not read this" are different, and the confirm queue
    needs the difference.
    """

    name = "trained-reader"

    def __init__(self, predictor: RegionPredictor, floor: float = 0.5) -> None:
        if not 0.0 <= floor <= 1.0:
            raise ValueError("the certainty floor is a share, 0 to 1")
        self._predictor = predictor
        self._floor = floor

    @property
    def version(self) -> str:
        return f"{self._predictor.name}:{self._predictor.version}"

    def read(self, doc_type: DocType, page: Path, crops: list[Crop]) -> DocumentReading:
        reading = DocumentReading()
        for crop in crops:
            prediction = self._predictor.predict(doc_type, crop.path)
            if prediction.kind == "nothing":
                continue
            if prediction.kind == "unreadable" or prediction.certainty < self._floor:
                reading.unreadable.append(crop.index)
                continue
            self._place(reading, crop.index, prediction)
        reading.unreadable = sorted(set(reading.unreadable))
        return reading

    def _place(self, reading: DocumentReading, index: int, prediction: Prediction) -> None:
        """
        File one prediction under the region it was made from.

        A prediction whose required fields came back empty is treated as
        unreadable rather than written as a blank. A medicine with no
        drug name is not a medicine, and a value with no number is not a
        value.
        """
        if prediction.kind == "regimen_line":
            drug, dose = prediction.text("drug_text"), prediction.text("dose_text")
            if not drug or not dose:
                reading.unreadable.append(index)
                return
            reading.lines.append(
                RegimenLine(
                    box_index=index,
                    drug_text=drug,
                    dose_text=dose,
                    schedule_text=prediction.text("schedule_text") or None,
                )
            )
        elif prediction.kind == "lab_value":
            code, value = prediction.text("analyte_code"), prediction.text("value_text")
            if not code or not value:
                reading.unreadable.append(index)
                return
            reading.values.append(
                LabValue(
                    box_index=index,
                    analyte_code=code,
                    value_text=value,
                    unit_text=prediction.text("unit_text") or None,
                )
            )
        elif prediction.kind == "requested_test":
            code = prediction.text("analyte_code")
            if not code:
                reading.unreadable.append(index)
                return
            reading.orders.append(RequestedTest(box_index=index, analyte_code=code))
        elif prediction.kind == "advice":
            text = prediction.text("text")
            if not text:
                reading.unreadable.append(index)
                return
            reading.advice.append(Advice(box_index=index, text=text))
