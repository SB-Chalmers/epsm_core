"""Equal snapshots share one material inventory."""

from epsm_core import Building


def test_equal_snapshots_share_one_inventory():
    building = Building(preset="illustrative-reference")
    first, second = building.snapshot(), building.snapshot()
    assert first.quantities() is second.quantities()
    assert first.quantities() == building.quantities()
