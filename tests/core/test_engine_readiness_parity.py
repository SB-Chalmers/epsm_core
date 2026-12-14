"""Any building ready for EnergyPlus is ready for RC, apart from documented exceptions."""

import pytest

from epsm_core import Building, engine
from epsm_core.parity import (
    READINESS_EXCEPTIONS,
    ReadinessException,
    parity_buildings,
    readiness_gaps,
)


class CoreRCReadiness:
    """Core's own record of RC's limits, used when epsm_rc is not installed."""

    name = "epsm_rc"

    def check(self, building, *, weather=None):
        return building.readiness(engine="epsm_rc", weather=weather)


def _rc_engines():
    yield CoreRCReadiness()
    try:
        yield engine("rc")
    except ValueError:
        pass


def test_every_parity_building_is_ready_for_energyplus():
    energyplus = engine("energyplus")
    for case, building in parity_buildings().items():
        assert energyplus.check(building), case


@pytest.mark.parametrize("rc", list(_rc_engines()), ids=lambda rc: type(rc).__name__)
def test_rc_refuses_nothing_energyplus_accepts_beyond_documented_exceptions(rc):
    gaps = readiness_gaps(engine("energyplus"), rc)
    undocumented = [(gap.case, gap.message) for gap in gaps if gap.exception is None]
    assert not undocumented, (
        "RC refuses buildings EnergyPlus accepts; fix RC or document the case in "
        f"epsm_core.parity.READINESS_EXCEPTIONS: {undocumented}")


def test_exceptions_are_documented_completely():
    keys = [item.key for item in READINESS_EXCEPTIONS]
    assert len(set(keys)) == len(keys)
    for item in READINESS_EXCEPTIONS:
        assert item.engine and item.message and item.reason
        assert item.status in {"permanent", "planned", "version"}


def test_undocumented_refusals_are_reported():
    class Refuses:
        name = "toy"

        def check(self, building, *, weather=None):
            from epsm_core import Readiness

            return Readiness(unsupported=("toy refuses everything",))

    toy_exception = ReadinessException("toy", "toy", "refuses", "test", "permanent")
    cases = {"reference": Building(preset="illustrative-reference")}
    (gap,) = readiness_gaps(engine("energyplus"), Refuses(), cases)
    assert gap.exception is None and gap.case == "reference"
    (gap,) = readiness_gaps(engine("energyplus"), Refuses(), cases,
                            exceptions=(toy_exception,))
    assert gap.exception == toy_exception
    assert readiness_gaps(engine("energyplus"), Refuses(), {"empty": Building.empty()}) == ()
