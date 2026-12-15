"""Whole-building quantities still in place, for end-of-life accounting (#132)."""

import pytest
from epsm_data import Catalogue, RenovationCatalogue
from epsm_data.catalogue import reference_hvac_template
from epsm_data.renovation import SystemOperation

from epsm_core import Building, Footprint
from epsm_core.inventory import EndOfLifeInventory, InPlaceQuantity, MaterialQuantity
from epsm_core.specs import GeometrySpec
from epsm_core.measures import apply_candidates


@pytest.fixture(scope="module")
def library():
    return Catalogue.load()


@pytest.fixture(scope="module")
def renovations(library):
    return RenovationCatalogue.load(library)


@pytest.fixture(scope="module")
def base(library):
    return Building(
        preset="illustrative-reference",
        construction_set=library.get("mf_se02", state="existing").construction_set,
        geometry=GeometrySpec.from_footprint(Footprint.rectangle(30, 12), storeys=4,
                                             storey_height_m=2.8))


@pytest.fixture(scope="module")
def staged(base, renovations):
    first = apply_candidates(base, renovations.get("insulate_wall.stone_wool_200"))
    return apply_candidates(first, renovations.get("replace_window.u_0_90"))


def test_baseline_building_is_all_in_place(base):
    in_place = base.end_of_life_quantities()
    assert isinstance(in_place, EndOfLifeInventory)
    assert all(isinstance(row, InPlaceQuantity) for row in in_place)
    assert [row.quantity for row in in_place] == list(base.quantities())
    assert set(in_place.by_stage()) == {None}
    assert in_place.by_material() == base.quantities().by_material()
    assert in_place.total_mass_kg == pytest.approx(
        sum(q.mass_kg or 0.0 for q in base.quantities()))


def test_rows_name_the_stage_and_measure_that_installed_them(staged):
    first, second = staged.stages
    in_place = staged.end_of_life_quantities()
    assert len(in_place) == len(staged.quantities())
    rows = {row.quantity.occurrence_id: row for row in in_place}
    for flows, stage in ((first.material_flows, first), (second.material_flows, second)):
        for quantity in flows.installed:
            row = rows[quantity.occurrence_id]
            assert row.installed_stage_id == stage.stage_id
            assert row.installed_stage_order == stage.order
            assert row.installing_measure_id == stage.installing_measure(quantity.occurrence_id)
            assert row.installing_measure_id in stage.measure_ids
    assert set(in_place.by_stage()) == {None, first.stage_id, second.stage_id}


def test_removed_material_is_only_in_the_stage_flows(staged):
    second = staged.stages[1]
    removed = {q.occurrence_id for q in second.material_flows.removed}
    assert removed
    in_place = {row.quantity.occurrence_id for row in staged.end_of_life_quantities()}
    assert not removed & in_place
    before = {row.quantity.occurrence_id for row in staged.end_of_life_quantities(after_stage=1)}
    assert removed <= before
    assert before - removed <= in_place


def test_after_stage_reports_the_state_after_that_stage(staged):
    first = staged.stages[0]
    in_place = staged.end_of_life_quantities(after_stage=1)
    assert len(in_place) == len(first.after.quantities())
    assert set(in_place.by_stage()) == {None, first.stage_id}
    with pytest.raises(ValueError, match="No renovation stage"):
        staged.end_of_life_quantities(after_stage=9)


def test_unknown_mass_makes_the_inventory_incomplete():
    def quantity(name, mass, kind="material", count=None):
        return MaterialQuantity(name, "m." + name, "e", "c", "l", 1.0, 0.1, mass,
                                kind=kind, count=count)

    known = EndOfLifeInventory([InPlaceQuantity(quantity("a", 5.0)),
                                InPlaceQuantity(quantity("pump", None, "equipment", 1.0))])
    assert known.complete and known.total_mass_kg == pytest.approx(5.0)
    unknown = EndOfLifeInventory([*known, InPlaceQuantity(quantity("b", None), "s1", 1, "m1")])
    assert not unknown.complete
    assert unknown.total_mass_kg == pytest.approx(5.0)
    groups = unknown.by_stage()
    assert groups[None]["complete"] and not groups["s1"]["complete"]
    assert unknown.by_material()["m.b"]["mass_kg"] is None
    data = unknown.to_dict()
    assert data[-1]["installed_stage_id"] == "s1"
    assert data[-1]["installing_measure_id"] == "m1"
    assert data[-1]["occurrence_id"] == "b"


def test_dated_steps_give_the_installation_year(base):
    dated = base.renovate(SystemOperation("replace_hvac", reference_hvac_template()), year=2030)
    rows = dated.end_of_life_quantities()
    stage = dated.stages[0]
    years = {row.installed_year for row in rows if row.installed_stage_id == stage.stage_id}
    assert years == {2030}
    assert rows.by_stage()[stage.stage_id]["installed_year"] == 2030
    assert {row.installed_year for row in rows if row.installed_stage_id is None} == {None}
