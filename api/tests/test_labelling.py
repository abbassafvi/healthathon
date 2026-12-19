"""
The labelling tool: the task list, and who has labelled what.

Two properties carry the whole point of two annotators, and both are
tested here: nobody sees another annotator's answer, and nobody labels
the same crop twice.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from healthathon.labelling import app as labelling_app
from healthathon.labelling.ingest import MANIFEST, Task
from healthathon.labelling.store import LABELS, Store
from healthathon.training.dataset import DatasetError, read_jsonl


def write_tasks(root: Path, count: int, pages: int = 1) -> list[Task]:
    root.mkdir(parents=True, exist_ok=True)
    tasks = []
    for page in range(pages):
        digest = f"page{page:02d}"
        for i in range(count):
            tasks.append(
                Task(
                    task_id=f"{digest}:{i}",
                    page_digest=digest,
                    doc_type="prescription",
                    index=i,
                    crop_file=f"{digest}/{digest}-{i:03d}.png",
                    x=0.1,
                    y=0.1 * i,
                    w=0.5,
                    h=0.05,
                )
            )
    with (root / MANIFEST).open("w", encoding="utf-8") as handle:
        for t in tasks:
            handle.write(json.dumps(t.__dict__, sort_keys=True) + "\n")
    return tasks


MEDICINE = {"drug_text": "Tab. Metformin", "dose_text": "500 mg"}


class TestHandingOut:
    def test_a_fresh_set_hands_out_the_first_crop(self, tmp_path: Path) -> None:
        write_tasks(tmp_path, 3)
        assert Store(tmp_path).next_for("ann-1").task_id == "page00:0"  # type: ignore[union-attr]

    def test_nobody_is_given_the_same_crop_twice(self, tmp_path: Path) -> None:
        write_tasks(tmp_path, 3)
        store = Store(tmp_path)
        store.record("page00:0", "ann-1", "nothing", {}, 2.0)
        assert Store(tmp_path).next_for("ann-1").task_id == "page00:1"  # type: ignore[union-attr]

    def test_a_second_annotator_still_gets_the_first_crop(self, tmp_path: Path) -> None:
        # One label is not enough: the crop needs two independent reads.
        write_tasks(tmp_path, 3)
        Store(tmp_path).record("page00:0", "ann-1", "nothing", {}, 2.0)
        assert Store(tmp_path).next_for("ann-2").task_id == "page00:0"  # type: ignore[union-attr]

    def test_a_crop_two_people_have_read_is_not_handed_out_again(self, tmp_path: Path) -> None:
        write_tasks(tmp_path, 2)
        store = Store(tmp_path)
        store.record("page00:0", "ann-1", "nothing", {}, 1.0)
        store.record("page00:0", "ann-2", "nothing", {}, 1.0)
        assert Store(tmp_path).next_for("ann-3").task_id == "page00:1"  # type: ignore[union-attr]

    def test_an_exhausted_set_hands_out_nothing(self, tmp_path: Path) -> None:
        write_tasks(tmp_path, 1)
        store = Store(tmp_path)
        store.record("page00:0", "ann-1", "nothing", {}, 1.0)
        store.record("page00:0", "ann-2", "nothing", {}, 1.0)
        assert Store(tmp_path).next_for("ann-1") is None


class TestRecording:
    def test_one_person_cannot_label_a_crop_twice(self, tmp_path: Path) -> None:
        write_tasks(tmp_path, 1)
        store = Store(tmp_path)
        store.record("page00:0", "ann-1", "nothing", {}, 1.0)
        with pytest.raises(ValueError, match="already labelled"):
            store.record("page00:0", "ann-1", "regimen_line", MEDICINE, 1.0)

    def test_a_label_the_pipeline_cannot_train_on_is_refused(self, tmp_path: Path) -> None:
        write_tasks(tmp_path, 1)
        with pytest.raises(DatasetError, match="dose_text"):
            Store(tmp_path).record(
                "page00:0", "ann-1", "regimen_line", {"drug_text": "Tab. X"}, 1.0
            )

    def test_a_refused_label_is_not_written(self, tmp_path: Path) -> None:
        write_tasks(tmp_path, 1)
        with pytest.raises(DatasetError):
            Store(tmp_path).record("page00:0", "ann-1", "regimen_line", {}, 1.0)
        assert not (tmp_path / LABELS).exists()

    def test_an_unknown_crop_is_refused(self, tmp_path: Path) -> None:
        write_tasks(tmp_path, 1)
        with pytest.raises(KeyError):
            Store(tmp_path).record("nope:9", "ann-1", "nothing", {}, 1.0)

    def test_how_long_it_took_is_kept(self, tmp_path: Path) -> None:
        # The only reason: turning the staffing estimate into a number.
        write_tasks(tmp_path, 1)
        assert Store(tmp_path).record("page00:0", "ann-1", "nothing", {}, 4.27).seconds == 4.3


class TestAgreement:
    def label_both(self, tmp_path: Path, task_id: str, first: dict, second: dict) -> None:
        store = Store(tmp_path)
        store.record(task_id, "ann-1", first["kind"], first.get("fields", {}), 1.0)
        store.record(task_id, "ann-2", second["kind"], second.get("fields", {}), 1.0)

    def test_two_matching_reads_become_a_training_example(self, tmp_path: Path) -> None:
        write_tasks(tmp_path, 1)
        self.label_both(
            tmp_path,
            "page00:0",
            {"kind": "regimen_line", "fields": MEDICINE},
            {"kind": "regimen_line", "fields": MEDICINE},
        )
        out = tmp_path / "set.jsonl"
        assert Store(tmp_path).export(out) == 1
        assert list(read_jsonl(out))[0].fields == MEDICINE

    def test_two_different_reads_are_left_out_rather_than_picked_between(
        self, tmp_path: Path
    ) -> None:
        write_tasks(tmp_path, 1)
        self.label_both(
            tmp_path,
            "page00:0",
            {"kind": "regimen_line", "fields": MEDICINE},
            {"kind": "unreadable"},
        )
        out = tmp_path / "set.jsonl"
        assert Store(tmp_path).export(out) == 0
        assert Store(tmp_path).disagreements() == ["page00:0"]

    def test_a_crop_only_one_person_read_is_not_exported(self, tmp_path: Path) -> None:
        write_tasks(tmp_path, 1)
        Store(tmp_path).record("page00:0", "ann-1", "nothing", {}, 1.0)
        assert Store(tmp_path).export(tmp_path / "set.jsonl") == 0

    def test_agreement_is_the_share_both_read_the_same_way(self, tmp_path: Path) -> None:
        write_tasks(tmp_path, 4)
        for i in range(3):
            self.label_both(tmp_path, f"page00:{i}", {"kind": "nothing"}, {"kind": "nothing"})
        self.label_both(tmp_path, "page00:3", {"kind": "nothing"}, {"kind": "unreadable"})
        assert Store(tmp_path).agreement() == 0.75

    def test_agreement_is_none_before_anything_is_fully_labelled(self, tmp_path: Path) -> None:
        write_tasks(tmp_path, 2)
        assert Store(tmp_path).agreement() is None


class TestProgress:
    def test_progress_counts_what_is_left_for_this_person(self, tmp_path: Path) -> None:
        write_tasks(tmp_path, 3)
        Store(tmp_path).record("page00:0", "ann-1", "nothing", {}, 1.0)
        mine = Store(tmp_path).progress("ann-1")
        assert (mine.total, mine.labels, mine.complete, mine.remaining_for_me) == (3, 1, 0, 2)

    def test_another_person_still_has_all_of_them(self, tmp_path: Path) -> None:
        write_tasks(tmp_path, 3)
        Store(tmp_path).record("page00:0", "ann-1", "nothing", {}, 1.0)
        assert Store(tmp_path).progress("ann-2").remaining_for_me == 3


class TestWeb:
    def client(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
        monkeypatch.setenv("HEALTHATHON_LABELLING_ROOT", str(tmp_path))
        return TestClient(labelling_app.app)

    def test_the_page_loads(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        write_tasks(tmp_path, 1)
        assert self.client(tmp_path, monkeypatch).get("/").status_code == 200

    def test_next_returns_a_crop_and_the_progress(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        write_tasks(tmp_path, 2)
        body = self.client(tmp_path, monkeypatch).get("/api/next?annotator=ann-1").json()
        assert body["task"]["task_id"] == "page00:0"
        assert body["progress"]["total"] == 2

    def test_next_never_carries_another_annotators_answer(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The agreement rate is worthless if one annotator can see the
        # other's reading, so the payload must not carry one at all.
        write_tasks(tmp_path, 1)
        Store(tmp_path).record("page00:0", "ann-1", "regimen_line", MEDICINE, 1.0)
        body = self.client(tmp_path, monkeypatch).get("/api/next?annotator=ann-2").json()
        assert "Metformin" not in json.dumps(body)

    def test_an_anonymous_annotator_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        write_tasks(tmp_path, 1)
        assert self.client(tmp_path, monkeypatch).get("/api/next?annotator=  ").status_code == 422

    def test_a_label_posts_and_advances(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        write_tasks(tmp_path, 2)
        client = self.client(tmp_path, monkeypatch)
        posted = client.post(
            "/api/label",
            json={"task_id": "page00:0", "annotator": "ann-1", "kind": "nothing"},
        )
        assert posted.status_code == 200
        assert client.get("/api/next?annotator=ann-1").json()["task"]["task_id"] == "page00:1"

    def test_a_repeat_label_is_a_conflict(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        write_tasks(tmp_path, 1)
        client = self.client(tmp_path, monkeypatch)
        body = {"task_id": "page00:0", "annotator": "ann-1", "kind": "nothing"}
        client.post("/api/label", json=body)
        assert client.post("/api/label", json=body).status_code == 409

    def test_a_half_filled_medicine_is_refused_with_a_reason(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        write_tasks(tmp_path, 1)
        reply = self.client(tmp_path, monkeypatch).post(
            "/api/label",
            json={
                "task_id": "page00:0",
                "annotator": "ann-1",
                "kind": "regimen_line",
                "fields": {"drug_text": "Tab. X"},
            },
        )
        assert reply.status_code == 422
        assert "dose_text" in reply.json()["detail"]

    def test_a_crop_request_cannot_walk_out_of_the_crops_directory(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        write_tasks(tmp_path, 1)
        client = self.client(tmp_path, monkeypatch)
        assert client.get("/api/crop/..%2F..%2Fetc/passwd").status_code in (400, 404)

    def test_a_missing_crop_is_404(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        write_tasks(tmp_path, 1)
        assert (
            self.client(tmp_path, monkeypatch).get("/api/crop/page00/nope.png").status_code == 404
        )

    def test_the_vocabulary_offers_the_molecules(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        write_tasks(tmp_path, 1)
        body = self.client(tmp_path, monkeypatch).get("/api/vocabulary").json()
        assert "metformin" in body["molecules"]
        assert "unreadable" in body["kinds"] and "nothing" in body["kinds"]
