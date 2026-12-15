"""Shared hourly schedules are encoded once, giving exactly from_dict's text."""

import json

from epsm_core import Building
from epsm_core.resolved import ResolvedBuildingInput, resolve_snapshot_inputs


def test_resolved_text_equals_canonical_from_dict(synthetic_weather):
    snapshot = Building(preset="illustrative-reference").snapshot()
    resolved = resolve_snapshot_inputs(snapshot, synthetic_weather, engine="epsm_rc").resolved
    assert ResolvedBuildingInput.from_dict(json.loads(resolved._json))._json == resolved._json
    assert "shared:" not in resolved._json


def test_snapshot_to_building_keeps_its_snapshot():
    snapshot = Building(preset="illustrative-reference").snapshot()
    assert snapshot.to_building().snapshot() == snapshot
