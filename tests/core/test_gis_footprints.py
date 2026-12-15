"""GIS footprint readers: GeoJSON, Overpass JSON and OGR files into metric geometry."""

import json

import pytest
from shapely.geometry import Polygon, box

from epsm_core.specs import GeometrySpec
from epsm_core.gis import (
    GisFootprint,
    footprint_from_geojson,
    footprint_from_osm,
    footprint_from_overpass,
    footprints_from_file,
    footprints_from_geojson,
)

pytest.importorskip("pyproj")

# A 20 m x 10 m rectangle in SWEREF99 TM near Gothenburg, with a 4 m x 2 m courtyard.
X0, Y0 = 319000.0, 6399000.0
OUTER = [[X0, Y0], [X0 + 20, Y0], [X0 + 20, Y0 + 10], [X0, Y0 + 10], [X0, Y0]]
INNER = [[X0 + 8, Y0 + 4], [X0 + 8, Y0 + 6], [X0 + 12, Y0 + 6], [X0 + 12, Y0 + 4], [X0 + 8, Y0 + 4]]


def collection(*features):
    return {"type": "FeatureCollection", "features": list(features)}


def feature(geometry, **properties):
    return {"type": "Feature", "geometry": geometry, "properties": properties}


def test_metric_geojson_keeps_coordinates_holes_and_crs():
    source = feature({"type": "Polygon", "coordinates": [OUTER, INNER]}, height="9 m", levels=3)
    original = json.dumps(source)
    footprint = footprint_from_geojson(source, crs="EPSG:3006")
    assert json.dumps(source) == original
    assert footprint.crs == footprint.source_crs == "EPSG:3006"
    assert footprint.area_m2 == pytest.approx(200 - 8)
    assert footprint.polygon.bounds == (X0, Y0, X0 + 20, Y0 + 10)
    assert len(footprint.polygon.interiors) == 1
    assert footprint.source == "geojson#feature/0"


def test_geometry_uses_source_height_and_records_evidence():
    footprint = footprint_from_geojson(
        feature({"type": "Polygon", "coordinates": [OUTER]}, **{"building:levels": "3",
                                                                "height": "9.6 m"}),
        crs="EPSG:3006",
    )
    evidence = footprint.height_evidence()
    assert (evidence.storeys, evidence.storey_height_m) == (3, pytest.approx(3.2))
    assert evidence.storeys_source == "building:levels"
    assert evidence.storey_height_source == "height / storeys"
    assert evidence.height_status == "inferred"
    geometry = footprint.geometry()
    assert isinstance(geometry, GeometrySpec)
    assert geometry.source_crs == "EPSG:3006"
    assert geometry.parts[0].height_status == "inferred"
    assert geometry.conditioned_floor_area_m2 == pytest.approx(600)


def test_caller_values_override_source_and_mark_assumed():
    footprint = GisFootprint(box(0, 0, 10, 8), "EPSG:3006", "EPSG:3006", "x", {"levels": 5})
    geometry = footprint.geometry(storeys=2, storey_height_m=3)
    assert geometry.parts[0].storey_elevations_m == (0, 3, 6)
    assert geometry.parts[0].height_status == "assumed"


@pytest.mark.parametrize(
    ("properties", "message"),
    [
        ({}, "storey count"),
        ({"levels": 2}, "No height"),
        ({"levels": 2.5, "height": 7}, "whole number"),
        ({"levels": 2, "height": "tall"}, "positive finite"),
        ({"levels": 0, "height": 6}, "positive finite"),
        ({"levels": True, "height": 6}, "positive finite"),
    ],
)
def test_missing_or_bad_height_evidence_is_never_filled_in(properties, message):
    footprint = GisFootprint(box(0, 0, 10, 8), "EPSG:3006", "EPSG:3006", "x", properties)
    with pytest.raises(ValueError, match=message):
        footprint.geometry()


def test_lonlat_geojson_goes_to_utm_and_keeps_area():
    # About 30 m x 20 m in Gothenburg (lon 11.97, lat 57.70).
    lon, lat, dlon, dlat = 11.97, 57.70, 30 / 59600, 20 / 111300
    ring = [[lon, lat], [lon + dlon, lat], [lon + dlon, lat + dlat], [lon, lat + dlat], [lon, lat]]
    footprint = footprint_from_geojson({"type": "Polygon", "coordinates": [ring]})
    assert footprint.source_crs == "EPSG:4326"
    assert footprint.crs == "EPSG:32632"
    assert footprint.area_m2 == pytest.approx(600, rel=0.02)
    sweref = footprint_from_geojson({"type": "Polygon", "coordinates": [ring]},
                                    target_crs="EPSG:3006")
    assert sweref.crs == "EPSG:3006"
    assert sweref.area_m2 == pytest.approx(footprint.area_m2, rel=0.002)


def test_collection_shares_one_frame_and_skips_on_request():
    neighbour = [[X0 + 20, Y0], [X0 + 30, Y0], [X0 + 30, Y0 + 10], [X0 + 20, Y0 + 10]]
    data = collection(
        feature({"type": "Polygon", "coordinates": [OUTER]}, name="a"),
        feature({"type": "Point", "coordinates": [X0, Y0]}, name="b"),
        feature({"type": "Polygon", "coordinates": [neighbour]}, name="c"),
    )
    with pytest.raises(ValueError, match="feature 1: expected Polygon"):
        footprints_from_geojson(data, crs="EPSG:3006")
    footprints = footprints_from_geojson(data, crs="EPSG:3006", skip_invalid=True)
    assert [f.properties["name"] for f in footprints] == ["a", "c"]
    assert footprints[0].polygon.touches(footprints[1].polygon)
    assert footprints[1].source == "geojson#feature/2"
    with pytest.raises(IndexError):
        footprint_from_geojson(collection(data["features"][0]), feature=1, crs="EPSG:3006")


def test_multipolygon_becomes_separate_parts(tmp_path):
    a = [[X0, Y0], [X0 + 10, Y0], [X0 + 10, Y0 + 10], [X0, Y0 + 10], [X0, Y0]]
    b = [[X0 + 20, Y0], [X0 + 30, Y0], [X0 + 30, Y0 + 10], [X0 + 20, Y0 + 10], [X0 + 20, Y0]]
    path = tmp_path / "parts.geojson"
    path.write_text(json.dumps({"type": "MultiPolygon", "coordinates": [[a], [b]]}))
    footprint = footprint_from_geojson(path, crs="EPSG:3006")
    assert footprint.source == "parts.geojson#feature/0"
    geometry = footprint.geometry(storeys=1, storey_height_m=3)
    assert len(geometry.parts) == 2


def test_rejects_unsupported_input():
    with pytest.raises(ValueError, match="Unsupported GeoJSON type"):
        footprints_from_geojson({"type": "LineString", "coordinates": [[0, 0], [1, 1]]})
    with pytest.raises(ValueError, match="two-dimensional"):
        footprint_from_geojson(
            {"type": "Polygon", "coordinates": [[[0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 0, 1]]]},
            crs="EPSG:3006",
        )
    with pytest.raises(ValueError, match="projected CRS in metres"):
        footprint_from_geojson({"type": "Polygon", "coordinates": [OUTER]}, crs="EPSG:3006",
                               target_crs="EPSG:4326")


def overpass(lon=11.97, lat=57.70):
    d = 0.0002
    nodes = {
        1: (lon, lat), 2: (lon + 2 * d, lat), 3: (lon + 2 * d, lat + d), 4: (lon, lat + d),
        5: (lon + 0.5 * d, lat + 0.3 * d), 6: (lon + 1.5 * d, lat + 0.3 * d),
        7: (lon + 1.5 * d, lat + 0.7 * d), 8: (lon + 0.5 * d, lat + 0.7 * d),
    }
    return {
        "elements": [
            *({"type": "node", "id": k, "lon": x, "lat": y} for k, (x, y) in nodes.items()),
            # The outer ring is split over two ways, as OSM relations often are.
            {"type": "way", "id": 10, "nodes": [1, 2, 3], "tags": {"source": "survey"}},
            {"type": "way", "id": 11, "nodes": [3, 4, 1]},
            {"type": "way", "id": 12, "nodes": [5, 6, 7, 8, 5]},
            {"type": "way", "id": 20, "nodes": [1, 2, 3, 4, 1],
             "tags": {"building": "yes", "building:levels": "4", "height": "12"}},
            {"type": "relation", "id": 30,
             "tags": {"type": "multipolygon", "building": "apartments", "building:levels": "5",
                      "height": "15"},
             "members": [{"type": "way", "ref": 10, "role": "outer"},
                         {"type": "way", "ref": 11, "role": "outer"},
                         {"type": "way", "ref": 12, "role": "inner"}]},
        ]
    }


def test_overpass_way():
    footprint = footprint_from_overpass(overpass(), way_id=20)
    assert footprint.source == "osm:way/20"
    assert footprint.crs == "EPSG:32632"
    assert footprint.properties["building"] == "yes"
    assert footprint.geometry().parts[0].storey_elevations_m == (0, 3, 6, 9, 12)


def test_overpass_relation_assembles_split_outer_and_courtyard():
    footprint = footprint_from_overpass(overpass(), relation_id=30)
    assert footprint.source == "osm:relation/30"
    assert isinstance(footprint.polygon, Polygon)
    assert len(footprint.polygon.interiors) == 1
    solid = footprint_from_overpass(overpass(), way_id=20)
    assert footprint.area_m2 == pytest.approx(solid.area_m2 * (1 - 0.5 * 0.4), rel=1e-3)
    assert footprint.properties["building"] == "apartments"
    assert footprint.properties["source"] == "survey"
    assert footprint.height_evidence().storeys == 5


def test_overpass_errors():
    data = overpass()
    with pytest.raises(ValueError, match="exactly one"):
        footprint_from_overpass(data)
    with pytest.raises(ValueError, match="not in the response"):
        footprint_from_overpass(data, way_id=99)
    with pytest.raises(ValueError, match="not a closed ring"):
        footprint_from_overpass(data, way_id=10)
    data["elements"] = [e for e in data["elements"] if e.get("id") != 4 or e["type"] != "node"]
    with pytest.raises(ValueError, match="nodes missing"):
        footprint_from_overpass(data, way_id=20)


def test_osm_fetch_posts_one_query(monkeypatch):
    import io
    import urllib.request

    calls = []

    def fake_urlopen(request, timeout):
        calls.append((request.full_url, request.data.decode(), timeout))
        return io.BytesIO(json.dumps(overpass()).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    footprint = footprint_from_osm(url="https://www.openstreetmap.org/relation/30")
    assert footprint.source == "osm:relation/30"
    assert len(calls) == 1 and "relation%2830%29" in calls[0][1] and calls[0][2] == 30.0
    with pytest.raises(ValueError, match="Cannot read"):
        footprint_from_osm(url="https://example.org/node/1")


def test_vector_file(tmp_path):
    pytest.importorskip("pyogrio")
    from pyogrio.raw import write
    from shapely import to_wkb

    path = tmp_path / "buildings.gpkg"
    shapes = [box(X0, Y0, X0 + 10, Y0 + 8), box(X0 + 10, Y0, X0 + 20, Y0 + 8)]
    import numpy as np

    write(
        path, np.array([to_wkb(s) for s in shapes], dtype=object),
        [np.array([2, 3]), np.array([6.0, 9.0])], fields=["levels", "height"],
        geometry_type="Polygon", crs="EPSG:3006", driver="GPKG",
    )
    footprints = footprints_from_file(path)
    assert [f.source for f in footprints] == ["buildings.gpkg#feature/0", "buildings.gpkg#feature/1"]
    assert footprints[1].crs == "EPSG:3006"
    assert footprints[1].properties == {"levels": 3, "height": 9.0}
    assert type(footprints[1].properties["levels"]) is int
    assert footprints[1].geometry().parts[0].storey_elevations_m == (0, 3, 6, 9)
    with pytest.raises(FileNotFoundError):
        footprints_from_file(tmp_path / "missing.shp")


def test_projected_coordinates_give_the_same_geometry_as_local_ones():
    from shapely.affinity import translate

    local = Polygon([(0, 0), (20, 0), (20, 10), (12, 10), (12, 16), (0, 16)],
                    [[(3, 3), (3, 6), (6, 6), (6, 3)]])
    placed = GisFootprint(translate(local, X0, Y0), "EPSG:3006", "EPSG:3006", "x")
    projected = placed.geometry(storeys=3, storey_height_m=3)
    reference = GeometrySpec.from_footprint(local, storeys=3, storey_height_m=3)
    assert projected.conditioned_floor_area_m2 == pytest.approx(
        reference.conditioned_floor_area_m2)
    for a, b in zip(reference.facades(), projected.facades(), strict=True):
        assert (a.facade_id, a.azimuth_deg) == (b.facade_id, b.azimuth_deg)
        assert a.length_m == pytest.approx(b.length_m)
    assert projected.scene()["report"]["origin_m"] == [X0, Y0]


def test_skipped_and_read_features_log_shared_events(caplog):
    data = collection(
        feature({"type": "Polygon", "coordinates": [OUTER]}, name="a"),
        feature({"type": "Point", "coordinates": [X0, Y0]}, name="b"),
    )
    with caplog.at_level("INFO", logger="epsm_core.gis"):
        footprints_from_geojson(data, crs="EPSG:3006", skip_invalid=True)
    events = {getattr(record, "epsm_event", None): record for record in caplog.records}
    assert events["gis.feature.skipped"].epsm_context["source_id"].endswith("#feature/1")
    assert events["gis.footprints.read"].epsm_details == {"footprint_count": 1}
