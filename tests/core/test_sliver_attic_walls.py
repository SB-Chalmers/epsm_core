"""Attic walls below EnergyPlus's small-surface limit are lifted, never emitted (#92)."""

import gzip
from pathlib import Path

import numpy as np
import pytest
from shapely.geometry import Polygon, box

from epsm_core.runner import EnergyPlusRunner
from epsm_core.pipeline import resolve_geometry
from epsm_core.roofs import (
    MAX_SLIVER_EAVE_LIFT_M,
    MIN_ATTIC_WALL_AREA_M2,
    _attic_walls,
    _lift_sliver_attic_walls,
    roof_faces,
)
from epsm_core.specs import BuildingSpec, RoofSpec
from epsm_core.surface_checks import properties

CASE = Path(__file__).parent / "fixtures" / "failures" / "sliver-attic-wall.json.gz"
# Footprint of part_0 in the anonymised case: an 8 cm edge at a 1.7 cm eave.
OUTLINE = [
    (0.0, 11.165),
    (2.208, 3.898),
    (12.491, 7.033),
    (12.514, 6.953),
    (13.777, 7.347),
    (10.749, 17.23),
    (6.249, 15.794),
    (6.947, 13.27),
]
ROOF = RoofSpec(shape="gable", pitch_deg=11.62609269663525, topology="cold_attic")
BASE = 3.2757857773258716


def case_geometry():
    return BuildingSpec.model_validate_json(gzip.decompress(CASE.read_bytes()).decode()).geometry


def wall_areas(faces, polygon):
    return [properties(np.array(v))[0] for _, v in _attic_walls(faces, polygon, "p", BASE)]


def test_sliver_wall_is_lifted_to_minimum_area():
    polygon = Polygon(OUTLINE)
    faces = roof_faces(polygon, ROOF, BASE)
    assert min(wall_areas(faces, polygon)) < 0.001  # EnergyPlus warns and Core rejects
    plan = sorted((x, y) for f in faces for x, y, _ in f)
    volume = sum(Polygon([p[:2] for p in f]).area * sum(p[2] - BASE for p in f) / 3 for f in faces)

    faces, lifted = _lift_sliver_attic_walls(faces, polygon, "p", BASE)

    assert min(wall_areas(faces, polygon)) >= MIN_ATTIC_WALL_AREA_M2
    assert lifted["nodes"] == 2
    assert 0 < lifted["maximum_lift_m"] <= MAX_SLIVER_EAVE_LIFT_M
    assert sorted((x, y) for f in faces for x, y, _ in f) == plan  # plan never moves
    assert all(properties(np.array(f))[1][2] > 0 for f in faces)
    lifted_volume = sum(
        Polygon([p[:2] for p in f]).area * sum(p[2] - BASE for p in f) / 3 for f in faces
    )
    assert lifted_volume == pytest.approx(volume, rel=0.005)


@pytest.mark.parametrize("shape", ["gable", "mono_pitch", "hip"])
def test_roofs_without_slivers_are_unchanged(shape):
    if shape == "hip":
        pytest.importorskip("py_straight_skeleton")
    polygon = box(0, 0, 20, 10)
    faces = roof_faces(polygon, RoofSpec(shape=shape, pitch_deg=30), 6)
    before = [[list(p) for p in f] for f in faces]
    after, lifted = _lift_sliver_attic_walls(faces, polygon, "p", 6)
    assert lifted is None and after == before


def test_sliver_on_two_centimetre_edge_is_rejected():
    # Shorten the 8 cm edge to 1.5 cm: the wall would need a 13 cm lift.
    outline = list(OUTLINE)
    outline[3] = (12.491 + 0.015 * 0.276, 7.033 - 0.015 * 0.961)
    polygon = Polygon(outline)
    faces = roof_faces(polygon, ROOF, BASE)
    with pytest.raises(ValueError, match="footprint edge.*prepare_geometry"):
        _lift_sliver_attic_walls(faces, polygon, "p", BASE)


def test_failure_case_resolves_without_sliver_walls(building):
    resolved = resolve_geometry(building.updated(geometry=case_geometry()), panelize=True)
    walls = [f for f in resolved.graph.surfaces if f.cell_kind == "attic" and f.kind == "Wall"]
    assert min(f.area for f in walls) >= MIN_ATTIC_WALL_AREA_M2
    (record,) = [
        a
        for a in resolved.graph.approximations
        if isinstance(a, dict) and a.get("kind") == "sliver_attic_wall_removal"
    ]
    assert record["part_id"] == "part_0" and record["source_xy_changed"] is False
    # resolve_geometry checks directed-edge incidence and volume for every zone.


@pytest.mark.energyplus
def test_failure_case_passes_engine_surface_checks(building, energyplus, tmp_path):
    result = EnergyPlusRunner(energyplus).run(
        building.updated(geometry=case_geometry()),
        tmp_path / "sliver",
        review_psychrometric_warnings=False,
    )
    assert result.diagnostics["accepted"]
