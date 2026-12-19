"""
The trained reader, held to the same contract as every other agent.

The point of these tests is not that the model is right. It is that
whatever the model says, what comes out is something the pipeline can
write: grounded in a region, or sent to a person.
"""

from pathlib import Path

import pytest

from healthathon.config import Settings
from healthathon.uploads import factory
from healthathon.uploads.agent import Crop, DocType, drop_ungrounded
from healthathon.uploads.detector import Box
from healthathon.uploads.providers import ModelUnavailable
from healthathon.uploads.trained_agent import (
    NoModelPredictor,
    Prediction,
    TrainedDocumentAgent,
)


class FakePredictor:
    """Answers from a list, one per crop, in order."""

    name = "fake"
    version = "1"

    def __init__(self, answers: list[Prediction]) -> None:
        self._answers = list(answers)
        self.asked: list[Path] = []

    def predict(self, doc_type: DocType, crop: Path) -> Prediction:
        self.asked.append(crop)
        return self._answers.pop(0)


def crops(count: int) -> list[Crop]:
    return [
        Crop(
            index=i,
            path=Path(f"/tmp/crop-{i}.png"),
            storage_key=f"crops/x/{i}.png",
            labelled=Path(f"/tmp/crop-{i}-labelled.png"),
            box=Box(x=0.1, y=0.1 * i, w=0.5, h=0.05),
        )
        for i in range(count)
    ]


def line(drug: str = "Tab. Metformin", dose: str = "500 mg", **over: object) -> Prediction:
    fields = {"drug_text": drug, "dose_text": dose}
    fields.update({k: str(v) for k, v in over.items()})
    return Prediction(kind="regimen_line", certainty=0.9, fields=fields)


class TestGrounding:
    def test_every_reading_names_the_region_it_came_from(self) -> None:
        agent = TrainedDocumentAgent(FakePredictor([line(), line("Tab. X", "5 mg")]))
        reading = agent.read("prescription", Path("/tmp/page.png"), crops(2))
        assert [item.box_index for item in reading.lines] == [0, 1]

    def test_nothing_it_returns_can_be_dropped_as_ungrounded(self) -> None:
        # A hosted model can cite a region that does not exist, which is
        # what drop_ungrounded is for. This agent predicts one region at
        # a time, so the filter must never have anything to remove.
        given = crops(3)
        agent = TrainedDocumentAgent(FakePredictor([line(), line(), line()]))
        reading = agent.read("prescription", Path("/tmp/page.png"), given)
        assert drop_ungrounded(reading, len(given)) == reading

    def test_each_crop_is_read_once(self) -> None:
        predictor = FakePredictor([line(), line()])
        TrainedDocumentAgent(predictor).read("prescription", Path("/tmp/page.png"), crops(2))
        assert len(predictor.asked) == 2

    def test_the_crop_read_is_the_unlabelled_one(self) -> None:
        # The labelled copy has an index printed on it, which is ink the
        # model never saw in training.
        given = crops(1)
        predictor = FakePredictor([line()])
        TrainedDocumentAgent(predictor).read("prescription", Path("/tmp/page.png"), given)
        assert predictor.asked == [given[0].path]


class TestCommitting:
    def test_a_region_below_the_floor_goes_to_a_person(self) -> None:
        unsure = Prediction(kind="regimen_line", certainty=0.2, fields={"drug_text": "?"})
        agent = TrainedDocumentAgent(FakePredictor([unsure]), floor=0.5)
        reading = agent.read("prescription", Path("/tmp/page.png"), crops(1))
        assert reading.lines == []
        assert reading.unreadable == [0]

    def test_a_region_the_model_calls_unreadable_goes_to_a_person(self) -> None:
        agent = TrainedDocumentAgent(FakePredictor([Prediction(kind="unreadable", certainty=0.99)]))
        reading = agent.read("prescription", Path("/tmp/page.png"), crops(1))
        assert reading.unreadable == [0]

    def test_a_region_holding_nothing_is_not_reported_as_unreadable(self) -> None:
        agent = TrainedDocumentAgent(FakePredictor([Prediction(kind="nothing", certainty=0.99)]))
        reading = agent.read("prescription", Path("/tmp/page.png"), crops(1))
        assert reading.unreadable == []
        assert reading.lines == []

    def test_a_medicine_with_no_drug_name_is_not_written_as_a_blank(self) -> None:
        empty = Prediction(
            kind="regimen_line", certainty=0.99, fields={"drug_text": "", "dose_text": "500 mg"}
        )
        agent = TrainedDocumentAgent(FakePredictor([empty]))
        reading = agent.read("prescription", Path("/tmp/page.png"), crops(1))
        assert reading.lines == []
        assert reading.unreadable == [0]

    def test_a_value_with_no_number_is_not_written_as_a_blank(self) -> None:
        empty = Prediction(
            kind="lab_value", certainty=0.99, fields={"analyte_code": "hba1c", "value_text": ""}
        )
        agent = TrainedDocumentAgent(FakePredictor([empty]))
        reading = agent.read("lab_report", Path("/tmp/page.png"), crops(1))
        assert reading.values == []
        assert reading.unreadable == [0]

    def test_a_floor_outside_nought_to_one_is_refused(self) -> None:
        with pytest.raises(ValueError, match="0 to 1"):
            TrainedDocumentAgent(NoModelPredictor(), floor=1.5)


class TestKinds:
    def test_a_lab_value_carries_its_unit(self) -> None:
        answer = Prediction(
            kind="lab_value",
            certainty=0.9,
            fields={"analyte_code": "hba1c", "value_text": "7.4", "unit_text": "%"},
        )
        agent = TrainedDocumentAgent(FakePredictor([answer]))
        reading = agent.read("lab_report", Path("/tmp/page.png"), crops(1))
        assert (reading.values[0].value_text, reading.values[0].unit_text) == ("7.4", "%")

    def test_a_missing_schedule_is_none_not_an_empty_string(self) -> None:
        agent = TrainedDocumentAgent(FakePredictor([line()]))
        reading = agent.read("prescription", Path("/tmp/page.png"), crops(1))
        assert reading.lines[0].schedule_text is None

    def test_a_requested_test_is_not_a_value(self) -> None:
        answer = Prediction(kind="requested_test", certainty=0.9, fields={"analyte_code": "hba1c"})
        agent = TrainedDocumentAgent(FakePredictor([answer]))
        reading = agent.read("prescription", Path("/tmp/page.png"), crops(1))
        assert reading.values == [] and len(reading.orders) == 1

    def test_advice_is_kept_as_written(self) -> None:
        answer = Prediction(kind="advice", certainty=0.9, fields={"text": "Walk 30 minutes"})
        agent = TrainedDocumentAgent(FakePredictor([answer]))
        reading = agent.read("prescription", Path("/tmp/page.png"), crops(1))
        assert reading.advice[0].text == "Walk 30 minutes"


class TestUnconfigured:
    def test_with_no_bundle_it_refuses_rather_than_guessing(self) -> None:
        agent = TrainedDocumentAgent(NoModelPredictor())
        with pytest.raises(ModelUnavailable, match="HEALTHATHON_TRAINED_MODEL_PATH"):
            agent.read("prescription", Path("/tmp/page.png"), crops(1))

    def test_the_factory_builds_a_refusing_reader_when_asked_for_trained(self) -> None:
        settings = Settings(agent_provider="trained", trained_model_path=None)
        agent = factory.build_trained_agent(settings)
        with pytest.raises(ModelUnavailable):
            agent.read("prescription", Path("/tmp/page.png"), crops(1))

    def test_asking_for_trained_never_falls_back_to_a_hosted_model(self) -> None:
        # A page read by something other than what configuration named
        # must not be mistaken for a page read by the thing it named.
        settings = Settings(
            agent_provider="trained", trained_model_path=None, agent_api_key="would-work"
        )
        assert factory.build_trained_agent(settings).name == "trained-reader"

    def test_the_version_names_the_predictor_behind_it(self) -> None:
        assert TrainedDocumentAgent(NoModelPredictor()).version == "untrained:0"
