"""
The molecule vocabulary.

It matches a written name to a known molecule and says which kind of
unit its dose should carry. It does not judge the molecule, and nothing
here is shown to a patient.
"""

import pytest

from healthathon.training import molecules


class TestVocabulary:
    def test_every_molecule_the_clinic_named_is_present(self) -> None:
        names = molecules.canonical_names()
        assert len(names) == 18
        assert len(set(names)) == 18

    def test_the_seven_insulins_are_dosed_in_units(self) -> None:
        insulins = [m for m in molecules.MOLECULES if m.is_insulin]
        assert len(insulins) == 7
        assert all(m.dose_unit == "units" for m in insulins)

    def test_the_oral_agents_are_dosed_by_mass(self) -> None:
        assert molecules.find("metformin").dose_unit == "mass"  # type: ignore[union-attr]
        assert molecules.find("empagliflozin").dose_unit == "mass"  # type: ignore[union-attr]

    def test_no_alias_points_at_two_molecules(self) -> None:
        seen: dict[str, str] = {}
        for m in molecules.MOLECULES:
            for alias in m.aliases:
                assert alias not in seen, f"{alias} means both {seen.get(alias)} and {m.canonical}"
                seen[alias] = m.canonical

    def test_no_alias_collides_with_another_canonical_name(self) -> None:
        canonical = set(molecules.canonical_names())
        for m in molecules.MOLECULES:
            assert not (set(m.aliases) & (canonical - {m.canonical}))


class TestFind:
    def test_a_canonical_name_matches(self) -> None:
        assert molecules.find("metformin").canonical == "metformin"  # type: ignore[union-attr]

    def test_case_and_spacing_do_not_matter(self) -> None:
        assert molecules.find("  METFORMIN  ").canonical == "metformin"  # type: ignore[union-attr]

    def test_either_word_order_finds_an_insulin(self) -> None:
        first = molecules.find("insulin glargine")
        second = molecules.find("glargine insulin")
        assert first is not None and first == second

    def test_the_bare_insulin_name_matches(self) -> None:
        assert molecules.find("glargine").canonical == "glargine insulin"  # type: ignore[union-attr]

    def test_the_spellings_the_clinic_wrote_are_caught(self) -> None:
        # Taken from the list the clinic supplied, so a page written the
        # same way is not read as an unknown drug.
        assert molecules.find("glimiperide").canonical == "glimepiride"  # type: ignore[union-attr]
        assert molecules.find("empaglitlozin").canonical == "empagliflozin"  # type: ignore[union-attr]
        assert molecules.find("degludeg insulin").canonical == "degludec insulin"  # type: ignore[union-attr]

    def test_an_unknown_name_is_none_and_not_a_near_miss(self) -> None:
        # A near miss on a drug name is a guess, and this system does not
        # guess at drug names. It goes to a person instead.
        assert molecules.find("metfomin") is None
        assert molecules.find("glarg") is None

    def test_a_brand_is_not_in_the_vocabulary(self) -> None:
        # Brands live in a lookup built from the pharmacy's own list, not
        # in the code and not as model classes.
        assert molecules.find("glycomet") is None


class TestCombinations:
    @pytest.mark.parametrize(
        "written",
        [
            "Metformin + Glimepiride",
            "Metformin/Glimepiride",
            "Metformin and Glimepiride",
            "metformin-glimepiride",
        ],
    )
    def test_a_two_molecule_product_is_split_however_it_is_joined(self, written: str) -> None:
        found = [m.canonical for m in molecules.molecules_in(written)]
        assert found == ["metformin", "glimepiride"]

    def test_the_order_written_is_kept(self) -> None:
        found = [m.canonical for m in molecules.molecules_in("Glimepiride + Metformin")]
        assert found == ["glimepiride", "metformin"]

    def test_a_single_drug_is_one_part(self) -> None:
        assert molecules.split_combination("Metformin") == ["Metformin"]

    def test_an_unknown_part_is_left_out_rather_than_guessed(self) -> None:
        found = [m.canonical for m in molecules.molecules_in("Metformin + Something")]
        assert found == ["metformin"]

    def test_a_name_with_no_known_molecule_finds_none(self) -> None:
        assert molecules.molecules_in("Janumet") == []


class TestDoseUnit:
    def test_an_insulin_expects_units(self) -> None:
        assert molecules.dose_unit_for("Glargine Insulin") == "units"

    def test_an_oral_agent_expects_a_mass(self) -> None:
        assert molecules.dose_unit_for("Metformin") == "mass"

    def test_two_oral_agents_still_expect_a_mass(self) -> None:
        assert molecules.dose_unit_for("Metformin + Glimepiride") == "mass"

    def test_an_unknown_drug_expects_nothing(self) -> None:
        assert molecules.dose_unit_for("Janumet") is None

    def test_an_insulin_mixed_with_an_oral_agent_expects_nothing(self) -> None:
        # Neither answer is safe, so the check is not given a wrong one to
        # measure against.
        assert molecules.dose_unit_for("Metformin + Glargine Insulin") is None
