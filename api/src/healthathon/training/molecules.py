"""
The molecules the deploying hospital prescribes, and how written text is
matched back to one.

This is a vocabulary, not clinical knowledge. Nothing here judges a
molecule, compares it to another, or suggests one. It exists so a drug
written on a page can be matched to a known name, and so the dose beside
it can be checked against the right kind of unit.

A prescriber writes a brand, not a molecule. Brands are deliberately not
listed here: see `docs/trained-reader.md` for why they belong in a
lookup table loaded from the hospital's pharmacy list rather than being
baked into the code or learned as model classes.

The one reading-relevant fact carried per molecule is how its dose is
written. Insulin is dosed in units and an oral agent in milligrams, so
"12" beside an insulin and "12" beside metformin are different claims.
The `well_formed` check already asks whether a dose has a number and a
word; knowing which word to expect is what lets it ask the sharper
question.
"""

from dataclasses import dataclass
from typing import Literal

# How the dose is written, which decides what a well-formed dose looks
# like beside this molecule.
DoseUnit = Literal["units", "mass"]


@dataclass(frozen=True)
class Molecule:
    """One active molecule, and the written forms that mean it."""

    canonical: str
    dose_unit: DoseUnit
    # Written forms seen on a page that mean this molecule: word-order
    # variants and the misspellings worth catching. Not an abbreviation
    # list: add one only when a real page is seen to carry it.
    aliases: tuple[str, ...] = ()

    @property
    def is_insulin(self) -> bool:
        return self.dose_unit == "units"


def _insulin(canonical: str, *aliases: str) -> Molecule:
    """
    An insulin, under both word orders.

    A page may say "Insulin Glargine" or "Glargine Insulin", and both
    are the same molecule.
    """
    short = canonical.replace(" insulin", "").replace("insulin ", "").strip()
    both = {f"insulin {short}", f"{short} insulin", short, *aliases}
    return Molecule(canonical, "units", tuple(sorted(both - {canonical})))


MOLECULES: tuple[Molecule, ...] = (
    # Insulins, dosed in units.
    _insulin("regular insulin", "soluble insulin", "human regular insulin"),
    _insulin("lispro insulin"),
    _insulin("aspart insulin"),
    _insulin("nph insulin", "isophane insulin", "insulin isophane"),
    _insulin("glargine insulin"),
    _insulin("degludec insulin", "degludeg insulin", "insulin degludeg"),
    _insulin("icodec insulin"),
    # Oral and injectable non-insulin agents, dosed by mass.
    Molecule("vildagliptin", "mass"),
    Molecule("sitagliptin", "mass"),
    Molecule("linagliptin", "mass"),
    Molecule("metformin", "mass", ("metformin hydrochloride", "metformin hcl")),
    Molecule("glimepiride", "mass", ("glimiperide", "glimepride")),
    Molecule("gliclazide", "mass"),
    Molecule("voglibose", "mass"),
    Molecule("pioglitazone", "mass"),
    # Dosed by mass on the page even though it is injected weekly.
    Molecule("semaglutide", "mass"),
    Molecule("dapagliflozin", "mass"),
    Molecule("empagliflozin", "mass", ("empaglitlozin", "empagliflozine")),
)

_BY_NAME: dict[str, Molecule] = {}
for _m in MOLECULES:
    _BY_NAME[_m.canonical] = _m
    for _alias in _m.aliases:
        _BY_NAME[_alias] = _m

# What separates two molecules in a combination product, which is most of
# what is prescribed here. "Metformin + Glimepiride", "Metformin-Vilda".
_JOINERS = ("+", "/", " and ", " with ", "-")


def canonical_names() -> tuple[str, ...]:
    """Every molecule, for building a vocabulary or a report."""
    return tuple(m.canonical for m in MOLECULES)


def find(text: str) -> Molecule | None:
    """
    The molecule a written name means, or None.

    Exact match on the canonical name or a known alias, after folding
    case and whitespace. Nothing fuzzy: a near miss on a drug name is
    the kind of guess this system does not make, and an unmatched name
    goes to a person.
    """
    return _BY_NAME.get(" ".join(text.lower().split()))


def split_combination(text: str) -> list[str]:
    """
    The parts of a combination, as written. One part if it is not one.

    Splitting is textual and makes no claim that the parts are a real
    product. It exists so "Metformin + Glimepiride" can be matched as
    two molecules rather than failing as one unknown name.
    """
    parts = [" ".join(text.split())]
    for joiner in _JOINERS:
        parts = [piece for part in parts for piece in part.split(joiner)]
    return [p.strip() for p in parts if p.strip()]


def molecules_in(text: str) -> list[Molecule]:
    """
    Every known molecule in a written drug name, in the order written.

    A name holding one unknown part returns only what it did match. The
    caller decides what an incomplete match means; this does not guess
    the rest.
    """
    found = [find(part) for part in split_combination(text)]
    return [m for m in found if m is not None]


def dose_unit_for(text: str) -> DoseUnit | None:
    """
    Which kind of unit the dose beside this drug should carry.

    None when nothing matched, or when a combination mixes an insulin
    with an oral agent, because then neither answer is safe to assume.
    """
    units = {m.dose_unit for m in molecules_in(text)}
    return units.pop() if len(units) == 1 else None
