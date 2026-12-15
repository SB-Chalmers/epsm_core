"""Restoring a snapshot and re-checking unchanged schedules skip repeated work."""

import pytest

from epsm_core import Building
from epsm_core.building import BuildingElement, _restored_elements
from epsm_core.specs.physics import _SCHEDULE_CHECKS, UseSpec
from epsm_core.specs.schedules import ScheduleSpec


def test_restored_elements_match_one_by_one_decoding():
    data = Building(preset="illustrative-reference").snapshot().to_dict()
    restored = _restored_elements(data["elements"])
    expected = [BuildingElement.from_dict(record) for record in data["elements"]]
    assert [e.to_dict() for e in restored] == [e.to_dict() for e in expected]
    distinct = {id(e.construction) for e in restored if e.construction is not None}
    assert len(distinct) < len(restored)


def test_restored_building_keeps_its_snapshot_until_changed():
    snapshot = Building(preset="illustrative-reference").snapshot()
    building = snapshot.to_building()
    assert building.snapshot() is snapshot
    building.thermal_bridge_uplift_fraction = 0.25
    assert building.snapshot() != snapshot
    assert snapshot.to_building().snapshot() is snapshot


def test_restored_building_copies_on_later_assignment():
    original = Building(preset="illustrative-reference")
    building = original.snapshot().to_building()
    hvac = building.hvac
    building.hvac = hvac
    assert building.hvac is not hvac
    construction_set = building.construction_set
    building.construction_set = construction_set
    assert building.construction_set is not construction_set


def _use(**changes):
    use = Building(preset="illustrative-reference").operation
    return use.updated(**changes) if changes else use


def test_unchanged_schedules_are_checked_once():
    use = _use()
    _SCHEDULE_CHECKS.clear()
    use.updated(occupant_density_per_m2=use.occupant_density_per_m2)
    first = len(_SCHEDULE_CHECKS)
    assert first
    use.updated(occupant_density_per_m2=use.occupant_density_per_m2)
    assert len(_SCHEDULE_CHECKS) == first


def test_cached_checks_still_reject_invalid_schedules():
    use = _use()
    use.updated(occupant_density_per_m2=use.occupant_density_per_m2)
    with pytest.raises(ValueError, match="occupancy_fraction must lie in"):
        use.updated(occupancy_fraction=ScheduleSpec.constant(1.5))
    with pytest.raises(ValueError, match="below cooling setpoint"):
        use.updated(cooling_setpoint=ScheduleSpec.constant(15), cooling_enabled=True)
    with pytest.raises(ValueError, match="below cooling setpoint"):
        use.updated(cooling_setpoint=ScheduleSpec.constant(15), cooling_enabled=True)
    assert isinstance(use, UseSpec)
