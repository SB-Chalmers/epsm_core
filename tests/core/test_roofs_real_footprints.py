"""Pitched roofs on real footprints with near-coincident corners or skeleton events."""

import json
from pathlib import Path

import numpy as np
import pytest
from shapely.affinity import translate
from shapely.geometry import shape

from epsm_core import Building, Footprint
from epsm_core.pipeline import resolve_geometry
from epsm_core.preparation import prepare_geometry
from epsm_core.roofs import roof_faces
from epsm_core.specs import GeometrySpec, RoofSpec
from epsm_core.surface_checks import MIN_EDGE_M

pytest.importorskip("py_straight_skeleton")

ROOT = Path(__file__).parents[1] / "fixtures/footprints"
# Before the skeleton nodes were joined, these failed with near-coincident
# vertices (a few hundredths of a millimetre apart) or a nonplanar face.
CASES = [
    "0181-000338b8-c89a-45e2-93f5-f697c11fa8dc",
    "0181-016edab7-be03-40dd-ba56-7fcd2c93ed14",
    "0181-10936640-cfa4-49bd-afd0-b9764b376ecd",
]


def polygon(name):
    artifact = json.loads((ROOT / f"{name}.json").read_text())
    prepared = prepare_geometry(shape(artifact["source_geometry"]))
    assert prepared.status == "accepted"
    cleaned = prepared.cleaned_geometry
    return translate(cleaned, -cleaned.centroid.x, -cleaned.centroid.y)


@pytest.mark.parametrize("name", CASES, ids=lambda name: name[:13])
def test_hip_roof_on_real_footprint_meets_engine_edge_limit(name, synthetic_weather):
    outline = polygon(name)
    roof = RoofSpec(shape="hip", pitch_deg=30)
    faces = roof_faces(outline, roof, 6.0)
    for face in faces:
        v = np.array(face)
        assert np.linalg.norm(np.roll(v, -1, axis=0) - v, axis=1).min() >= MIN_EDGE_M
    footprint = Footprint(exterior=tuple(outline.exterior.coords)[:-1])
    geometry = GeometrySpec.from_footprint(footprint, storeys=2, storey_height_m=3, roof=roof)
    building = Building(preset="illustrative-reference", geometry=geometry)
    graph = resolve_geometry(building.to_spec(synthetic_weather)).graph
    attic = [s for s in graph.surfaces if s.cell_kind == "attic" and s.kind == "Roof"]
    assert sum(s.area for s in attic) > outline.area


def test_gable_ridge_moves_off_corners_it_would_nearly_cut(synthetic_weather):
    # Two corners of this footprint lie 0.2 mm and 2 mm from the halfway ridge.
    outline = polygon("1480-0a4698dc-0345-481f-ba5b-fe93d3cfced1")
    roof = RoofSpec(shape="gable", pitch_deg=30)
    for face in roof_faces(outline, roof, 6.0):
        v = np.array(face)
        assert np.linalg.norm(np.roll(v, -1, axis=0) - v, axis=1).min() >= MIN_EDGE_M
    footprint = Footprint(exterior=tuple(outline.exterior.coords)[:-1])
    geometry = GeometrySpec.from_footprint(footprint, storeys=2, storey_height_m=3, roof=roof)
    building = Building(preset="illustrative-reference", geometry=geometry)
    resolve_geometry(building.to_spec(synthetic_weather))
