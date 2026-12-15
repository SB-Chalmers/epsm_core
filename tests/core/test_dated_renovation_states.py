"""Dated renovation steps: a staged package as a sequence of dated building states."""

from dataclasses import replace

import pytest
from epsm_data import RenovationMeasure
from epsm_data.renovation import ConstructionOperation
from epsm_data.domain.enums import BuildingElement as Role

from epsm_core import Building


def _steps():
    building = Building(preset="illustrative-reference")
    wall = next(e for e in building.elements if e.role == Role.EXT_WALL)
    operation = ConstructionOperation("replace_element", wall.role, element=wall.construction)
    first = RenovationMeasure("first", "envelope", "First", "Test intervention", "wall",
                              operations=(operation,), target_element_ids=(wall.identifier,))
    return building, first, replace(first, measure_id="second")


def test_years_are_kept_on_stages_flows_and_lineage():
    building, first, second = _steps()
    staged = building.renovate(first, year=2027).renovate(second, year=2035)
    assert [stage.year for stage in staged.stages] == [2027, 2035]
    assert [flow.year for flow in staged.material_flows] == [2027, 2035]
    assert staged.material_flows[0].to_dict()["year"] == 2027
    assert "year=2027" in repr(staged.stages[0])
    assert staged.copy().stages == staged.stages
    lineage = staged.lineage_to_dict()
    assert [item["year"] for item in lineage["stages"]] == [2027, 2035]
    restored = Building.from_snapshot(staged.snapshot()).restore_lineage(lineage)
    assert restored.stages == staged.stages
    assert restored.material_flows == staged.material_flows


def test_undated_steps_stay_undated_and_old_lineage_restores():
    building, first, _ = _steps()
    child = building.renovate(first)
    assert child.stages[0].year is None
    lineage = child.lineage_to_dict()
    del lineage["stages"][0]["year"]
    restored = Building.from_snapshot(child.snapshot()).restore_lineage(lineage)
    assert restored.stages == child.stages


def test_steps_may_share_a_year():
    building, first, second = _steps()
    staged = building.renovate(first, year=2030).renovate(second, year=2030)
    assert [stage.year for stage in staged.stages] == [2030, 2030]


@pytest.mark.parametrize(("years", "message"), [
    ((2035, 2027), "before the previous step"),
    ((2027, None), "every renovation step"),
    ((None, 2027), "every renovation step"),
])
def test_years_must_be_consistent_and_ordered(years, message):
    building, first, second = _steps()
    child = building.renovate(first, year=years[0])
    with pytest.raises(ValueError, match=message):
        child.renovate(second, year=years[1])


@pytest.mark.parametrize("year", [True, 2027.0, "2027"])
def test_years_must_be_whole_calendar_years(year):
    building, first, _ = _steps()
    with pytest.raises(ValueError, match="whole calendar year"):
        building.renovate(first, year=year)


def test_restore_rejects_years_out_of_order_atomically():
    building, first, second = _steps()
    staged = building.renovate(first, year=2027).renovate(second, year=2035)
    invalid = staged.lineage_to_dict()
    invalid["stages"][0]["year"] = 2040
    before = staged.lineage_to_dict()
    with pytest.raises(ValueError, match="before the previous step"):
        staged.restore_lineage(invalid)
    assert staged.lineage_to_dict() == before
