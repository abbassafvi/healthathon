"""
The labelling contract, which annotation works to.

These tests are the specification a person labelling pages is held to.
If one of them changes, the annotation already done may no longer be
valid, so change them deliberately.
"""

import json

import pytest

from healthathon.training import splits
from healthathon.training.dataset import (
    DatasetError,
    Example,
    Region,
    page_group,
    read_jsonl,
    write_jsonl,
)


def example(**over: object) -> Example:
    base: dict[str, object] = {
        "crop_key": "crops/abc/0.png",
        "doc_type": "prescription",
        "region": Region(0.1, 0.2, 0.5, 0.05),
        "kind": "regimen_line",
        "page_group": "0123456789abcdef",
        "annotator": "ann-1",
        "fields": {"drug_text": "Tab. Metformin", "dose_text": "500 mg"},
    }
    base.update(over)
    return Example(**base)  # type: ignore[arg-type]


class TestExample:
    def test_a_medicine_needs_a_drug_and_a_dose(self) -> None:
        with pytest.raises(DatasetError, match="dose_text"):
            example(fields={"drug_text": "Tab. Metformin"})

    def test_a_blank_field_is_not_a_field(self) -> None:
        with pytest.raises(DatasetError, match="drug_text"):
            example(fields={"drug_text": "   ", "dose_text": "500 mg"})

    def test_a_schedule_is_optional(self) -> None:
        kept = example(
            fields={"drug_text": "Tab. Metformin", "dose_text": "500 mg", "schedule_text": "1-0-1"}
        )
        assert kept.fields["schedule_text"] == "1-0-1"

    def test_a_field_the_kind_does_not_have_is_refused(self) -> None:
        with pytest.raises(DatasetError, match="value_text"):
            example(fields={"drug_text": "Tab. X", "dose_text": "5 mg", "value_text": "142"})

    def test_unreadable_carries_no_fields_and_is_still_valid(self) -> None:
        assert example(kind="unreadable", fields={}).kind == "unreadable"

    def test_nothing_and_unreadable_are_different_labels(self) -> None:
        # The pipeline needs the difference: one region held no clinical
        # content, the other defeated a person. Collapsing them teaches a
        # model to answer where a person would not.
        assert example(kind="nothing", fields={}).kind != example(kind="unreadable", fields={}).kind

    def test_an_example_with_no_annotator_is_refused(self) -> None:
        with pytest.raises(DatasetError, match="agreement"):
            example(annotator="")

    def test_an_unknown_label_is_refused(self) -> None:
        with pytest.raises(DatasetError, match="not a label"):
            example(kind="diagnosis")


class TestRegion:
    def test_a_region_off_the_page_is_refused(self) -> None:
        with pytest.raises(DatasetError, match="outside the page"):
            Region(0.1, 0.2, 1.4, 0.05)

    def test_a_region_with_no_area_is_refused(self) -> None:
        with pytest.raises(DatasetError, match="no area"):
            Region(0.1, 0.2, 0.0, 0.05)


class TestPageGroup:
    def test_the_same_document_groups_the_same_way(self) -> None:
        assert page_group("doc-1", "salt") == page_group("doc-1", "salt")

    def test_a_different_salt_gives_a_different_group(self) -> None:
        assert page_group("doc-1", "salt") != page_group("doc-1", "other")

    def test_the_document_id_is_not_in_the_group(self) -> None:
        assert "doc-1" not in page_group("doc-1", "salt")

    def test_a_group_needs_a_salt(self) -> None:
        with pytest.raises(DatasetError, match="salt"):
            page_group("doc-1", "")


class TestJsonl:
    def test_a_set_survives_a_round_trip(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        path = tmp_path / "set.jsonl"
        written = [example(), example(kind="unreadable", fields={})]
        assert write_jsonl(path, written) == 2
        assert list(read_jsonl(path)) == written

    def test_a_bad_line_names_its_line_number(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        path = tmp_path / "set.jsonl"
        path.write_text('{"not": "an example"}\n', encoding="utf-8")
        with pytest.raises(DatasetError, match="line 1"):
            list(read_jsonl(path))

    def test_a_half_filled_label_fails_at_the_door(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        path = tmp_path / "set.jsonl"
        raw = {
            "crop_key": "crops/a/0.png",
            "doc_type": "prescription",
            "region": {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1},
            "kind": "lab_value",
            "page_group": "abcd",
            "annotator": "ann-1",
            "fields": {"analyte_code": "hba1c"},
        }
        path.write_text(json.dumps(raw) + "\n", encoding="utf-8")
        with pytest.raises(DatasetError, match="value_text"):
            list(read_jsonl(path))

    def test_a_blank_line_is_skipped(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        path = tmp_path / "set.jsonl"
        write_jsonl(path, [example()])
        path.write_text(path.read_text(encoding="utf-8") + "\n\n", encoding="utf-8")
        assert len(list(read_jsonl(path))) == 1


class TestSplit:
    def pages(self, count: int) -> list[Example]:
        return [
            example(page_group=f"page-{p}", crop_key=f"crops/{p}/{i}.png")
            for p in range(count)
            for i in range(3)
        ]

    def test_no_page_lands_in_two_parts(self) -> None:
        out = splits.split(self.pages(60), salt="s")
        groups = [{e.page_group for e in part} for part in (out.train, out.validation, out.test)]
        assert groups[0] & groups[1] == set()
        assert groups[0] & groups[2] == set()
        assert groups[1] & groups[2] == set()

    def test_every_example_lands_somewhere(self) -> None:
        examples = self.pages(60)
        out = splits.split(examples, salt="s")
        assert sum(out.sizes.values()) == len(examples)

    def test_the_same_salt_splits_the_same_way(self) -> None:
        examples = self.pages(40)
        assert splits.split(examples, "s").sizes == splits.split(examples, "s").sizes

    def test_a_different_salt_can_split_differently(self) -> None:
        examples = self.pages(80)
        first = {e.crop_key for e in splits.split(examples, "s").test}
        second = {e.crop_key for e in splits.split(examples, "other").test}
        assert first != second

    def test_a_split_needs_a_salt(self) -> None:
        with pytest.raises(DatasetError, match="reproducible"):
            splits.split(self.pages(4), salt="")

    def test_a_split_that_leaves_no_training_set_is_refused(self) -> None:
        with pytest.raises(DatasetError, match="something to train on"):
            splits.split(self.pages(4), salt="s", validation=0.5, test=0.5)


class TestCounts:
    def test_thin_classes_come_back_fewest_first(self) -> None:
        examples = [
            *[example(fields={"drug_text": "Metformin", "dose_text": "500 mg"}) for _ in range(9)],
            *[example(fields={"drug_text": "Glimepiride", "dose_text": "1 mg"}) for _ in range(2)],
            example(fields={"drug_text": "Sitagliptin", "dose_text": "100 mg"}),
        ]
        assert splits.thin_classes(examples, minimum=5) == [("sitagliptin", 1), ("glimepiride", 2)]

    def test_a_drug_is_counted_regardless_of_case(self) -> None:
        examples = [
            example(fields={"drug_text": "Metformin", "dose_text": "500 mg"}),
            example(fields={"drug_text": "metformin ", "dose_text": "500 mg"}),
        ]
        assert splits.drug_counts(examples) == {"metformin": 2}

    def test_label_counts_name_every_kind_present(self) -> None:
        examples = [example(), example(kind="unreadable", fields={})]
        assert splits.label_counts(examples) == {"regimen_line": 1, "unreadable": 1}
