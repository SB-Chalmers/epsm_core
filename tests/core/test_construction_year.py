"""A building's construction year is kept through snapshots and copies."""

import pytest

from epsm_core import Building


def test_construction_year_is_kept_through_snapshots_and_copies():
    building = Building(preset="illustrative-reference", construction_year=1965)
    saved = building.snapshot().to_dict()
    assert saved["schema"] == "epsm.building/10"
    assert saved["construction_year"] == 1965
    assert Building.from_snapshot(building.snapshot()).construction_year == 1965
    assert building.copy().construction_year == 1965
    restored = Building.from_snapshot(building.snapshot())
    assert restored.snapshot() == building.snapshot()


def test_buildings_without_a_year_keep_their_snapshot_schema_and_hash():
    building = Building(preset="illustrative-reference")
    assert building.construction_year is None
    before = building.snapshot()
    assert before.to_dict()["schema"] == "epsm.building/8"
    building.construction_year = 1972
    building.construction_year = None
    assert building.snapshot() == before


def test_renovated_children_keep_the_construction_year():
    from epsm_data.catalogue import reference_hvac_template
    from epsm_data.renovation import SystemOperation

    building = Building(preset="illustrative-reference", construction_year=1965)
    child = building.renovate(SystemOperation("replace_hvac", reference_hvac_template()),
                              year=2030)
    assert child.construction_year == 1965
    assert child.stages[0].before.to_building().construction_year == 1965


@pytest.mark.parametrize("year", [True, 1965.0, "1965"])
def test_construction_year_must_be_a_whole_year(year):
    with pytest.raises(ValueError, match="whole calendar year"):
        Building(construction_year=year)
