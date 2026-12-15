# File: gis.py
# Purpose: Read building footprints from GIS sources into metric Core geometry.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Sanjay Somanath
# License: MIT; see the project-root LICENSE for the full permission and warranty terms.
# Author: Sanjay Somanath <sanjay.somanath@chalmers.se>
# Project PI: Alexander Hollberg
# Computational Sustainable Design Group
# Research Area of Sustainable Built Environments
# Chalmers University of Technology, Gothenburg
# Date created: 2026-12-14
# Date modified: 2026-12-14
# Changelog:
#   2026-12-14 - Take over GeoJSON, OpenStreetMap and shapefile footprint import from epsm_rc.

"""Read building footprints from GIS sources into metric Core geometry.

Notes
-----
Each reader returns :class:`GisFootprint` objects: a two-dimensional polygon in a
metric projected CRS, the source properties and where the footprint came from.
``GisFootprint.geometry()`` extrudes it into a :class:`~epsm_core.specs.GeometrySpec`
and records which storey count and height were used and where they came from.

Coordinates are projected, never shifted to a local origin, so footprints read
together stay in one frame and can be placed next to each other (for example as
party-wall neighbours or context). Geographic input (lon/lat) goes to the UTM zone
that contains it unless ``target_crs`` names another metric CRS, such as
``"EPSG:3006"`` (SWEREF99 TM). Metric projected input is kept as it is.

Polygon holes (courtyards) and multipart footprints are kept. Missing storey or
height evidence is never filled in: supply an explicit assumption instead.

CRS handling needs the ``gis`` extra (``pyproj``); shapefiles and other OGR
formats also need ``pyogrio``. Importing this module needs neither.

Examples
--------
A GeoJSON polygon already in SWEREF99 TM, converted offline::

    from epsm_core.gis import footprint_from_geojson

    polygon = {
        "type": "Polygon",
        "coordinates": [[[0, 0], [10, 0], [10, 5], [0, 5], [0, 0]]],
    }
    footprint = footprint_from_geojson(polygon, crs="EPSG:3006")
    geometry = footprint.geometry(storeys=2, storey_height_m=3)
    assert geometry.conditioned_floor_area_m2 == 100
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Literal

from shapely import make_valid
from shapely import transform as transform_coordinates
from shapely.geometry import LineString, MultiPolygon, Polygon
from shapely.geometry import shape as shapely_shape
from shapely.ops import linemerge, polygonize, unary_union

from ._logging import context_logger
from ._logging import operation as logged_operation
from .specs.geometry import GeometrySpec

logger = context_logger(__name__)

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
"""Overpass endpoint used by :func:`footprint_from_osm` unless another is given."""

LEVEL_KEYS = ("building:levels", "levels", "floors", "num_floors", "storeys")
"""Source properties read, in order, as the number of above-grade storeys."""

STOREY_HEIGHT_KEYS = ("storey_height_m", "floor_height_m", "floor_height")
"""Source properties read, in order, as the storey height in metres."""

TOTAL_HEIGHT_KEYS = ("height", "building:height", "height_m")
"""Source properties read, in order, as the total building height in metres."""


@dataclass(frozen=True)
class HeightEvidence:
    """Storey count and height chosen for a footprint, and where each came from.

    Attributes
    ----------
    storeys : int
        Selected number of above-grade storeys.
    storey_height_m : float
        Selected uniform storey height in metres.
    storeys_source : str
        ``"caller"`` or the source property the storey count was read from.
    storey_height_source : str
        ``"caller"``, the property it was read from, or ``"<height key> / storeys"``
        when a total height was divided by the storey count.
    source_properties : Mapping[str, object]
        The height-related source properties that were present, unchanged.
    """

    storeys: int
    storey_height_m: float
    storeys_source: str
    storey_height_source: str
    source_properties: Mapping[str, object] = field(default_factory=dict)

    @property
    def height_status(self) -> Literal["inferred", "assumed"]:
        """Return ``"assumed"`` when the caller supplied a value, else ``"inferred"``.

        Notes
        -----
        Source tags such as OSM ``height`` are unverified, so they count as
        inferred rather than measured.
        """
        caller = "caller" in (self.storeys_source, self.storey_height_source)
        return "assumed" if caller else "inferred"


@dataclass(frozen=True)
class GisFootprint:
    """One building footprint read from a GIS source, in a metric projected CRS.

    Attributes
    ----------
    polygon : Polygon or MultiPolygon
        Valid two-dimensional footprint in metres, holes and parts kept.
    crs : str
        Metric CRS of ``polygon``, such as ``"EPSG:32633"`` or ``"EPSG:3006"``.
    source_crs : str
        CRS the source coordinates were read in.
    source : str
        Where the footprint came from, such as ``"osm:way/90851303"`` or
        ``"building.geojson#feature/2"``.
    properties : Mapping[str, object]
        Source attributes (OSM tags, GeoJSON or shapefile properties), read-only.

    Notes
    -----
    Construct through the readers in this module. The object holds values only:
    no file handles or service connections.
    """

    polygon: Polygon | MultiPolygon
    crs: str
    source_crs: str
    source: str
    properties: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "properties", MappingProxyType(dict(self.properties)))

    @property
    def area_m2(self) -> float:
        """Return the net footprint area in square metres."""
        return float(self.polygon.area)

    def height_evidence(self, *, storeys=None, storey_height_m=None) -> HeightEvidence:
        """Choose the storey count and height from caller values or source properties.

        Parameters
        ----------
        storeys : int, optional
            Explicit storey count. Otherwise read from :data:`LEVEL_KEYS`.
        storey_height_m : float, optional
            Explicit storey height in metres. Otherwise read from
            :data:`STOREY_HEIGHT_KEYS`, or a total height from
            :data:`TOTAL_HEIGHT_KEYS` divided by the storey count.

        Returns
        -------
        HeightEvidence
            Selected values and their sources.

        Raises
        ------
        ValueError
            A value is missing, not a positive finite number, or the storey count is
            not a whole number.
        """
        return _resolve_height(self.properties, storeys, storey_height_m)

    def geometry(self, *, storeys=None, storey_height_m=None, **options) -> GeometrySpec:
        """Extrude the footprint into a :class:`~epsm_core.specs.GeometrySpec`.

        Parameters
        ----------
        storeys : int, optional
            Explicit storey count; see :meth:`height_evidence`.
        storey_height_m : float, optional
            Explicit storey height in metres; see :meth:`height_evidence`.
        **options
            Other :meth:`GeometrySpec.from_footprint` keywords, such as
            ``orientation_deg`` or ``roof``. ``source_crs`` defaults to :attr:`crs`.

        Returns
        -------
        GeometrySpec
            New geometry whose parts carry the evidence-based ``height_status``.

        Raises
        ------
        ValueError
            Height evidence is missing or invalid, or the geometry is rejected.

        Examples
        --------
        Example::

            from shapely.geometry import box
            from epsm_core.gis import GisFootprint

            footprint = GisFootprint(
                box(0, 0, 10, 8), "EPSG:3006", "EPSG:3006", "example",
                {"building:levels": "3", "height": "9 m"},
            )
            geometry = footprint.geometry()
            assert geometry.parts[0].storey_elevations_m == (0, 3, 6, 9)
        """
        evidence = self.height_evidence(storeys=storeys, storey_height_m=storey_height_m)
        options.setdefault("source_crs", self.crs)
        options.setdefault("height_status", evidence.height_status)
        return GeometrySpec.from_footprint(
            self.polygon,
            storeys=evidence.storeys,
            storey_height_m=evidence.storey_height_m,
            **options,
        )


# ---------------------------------------------------------------------------
# Readers
# ---------------------------------------------------------------------------


@logged_operation("geometry.gis.geojson.load")
def footprints_from_geojson(source, *, crs=None, target_crs=None, skip_invalid=False):
    """Read every footprint in a GeoJSON file or mapping into one metric frame.

    Parameters
    ----------
    source : str, pathlib.Path or Mapping
        Local GeoJSON file, or a FeatureCollection, Feature, Polygon or
        MultiPolygon mapping. Relative paths refer to the working directory.
    crs : str, optional
        Source CRS. Default ``"EPSG:4326"``, as the GeoJSON standard says.
    target_crs : str, optional
        Metric CRS to project into. Default: the source CRS if it is metric,
        otherwise the UTM zone containing the features.
    skip_invalid : bool, default False
        Skip features that are not (Multi)Polygons or are empty, logging a warning
        for each, instead of raising.

    Returns
    -------
    list of GisFootprint
        One per feature, in source order, all in the same CRS.

    Raises
    ------
    ValueError
        Unsupported GeoJSON type, a non-polygon or 3-D feature (unless skipped), or
        an unusable CRS.
    OSError
        The file cannot be read.
    ImportError
        ``pyproj`` is not installed.

    Notes
    -----
    Reads only the named file and makes no network calls. Mappings are not changed.
    """
    data, label = _load_json(source)
    kind = data.get("type")
    if kind == "FeatureCollection":
        features = list(data.get("features") or [])
    elif kind == "Feature":
        features = [data]
    elif kind in ("Polygon", "MultiPolygon"):
        features = [{"type": "Feature", "geometry": data, "properties": {}}]
    else:
        raise ValueError(f"Unsupported GeoJSON type: {kind!r}")
    records = []
    for index, feature in enumerate(features):
        try:
            polygon = _polygon_from_mapping((feature or {}).get("geometry"))
        except ValueError as error:
            if not skip_invalid:
                raise ValueError(f"{label} feature {index}: {error}") from error
            logger.warning("Skipping GeoJSON feature %d: %s", index, error,
                           extra={"epsm_event": "gis.feature.skipped",
                                  "epsm_context": {"source_id": f"{label}#feature/{index}"},
                                  "epsm_details": {"reason": str(error)}})
            continue
        source_id = f"{label}#feature/{index}"
        records.append((polygon, dict(feature.get("properties") or {}), source_id))
    return _project(records, crs or "EPSG:4326", target_crs)


def footprint_from_geojson(source, *, feature=0, crs=None, target_crs=None):
    """Read one footprint from a GeoJSON file or mapping.

    Parameters
    ----------
    source : str, pathlib.Path or Mapping
        As for :func:`footprints_from_geojson`.
    feature : int, default 0
        Position of the feature in a FeatureCollection.
    crs, target_crs : str, optional
        As for :func:`footprints_from_geojson`.

    Returns
    -------
    GisFootprint
        The selected footprint. Its CRS is chosen from all features, so it matches
        the frame :func:`footprints_from_geojson` would use.

    Raises
    ------
    IndexError
        ``feature`` is outside the collection.
    ValueError, OSError, ImportError
        As for :func:`footprints_from_geojson`.
    """
    footprints = footprints_from_geojson(source, crs=crs, target_crs=target_crs)
    if not 0 <= feature < len(footprints):
        raise IndexError(f"feature={feature} but the source has {len(footprints)} features")
    return footprints[feature]


@logged_operation("geometry.gis.osm.load")
def footprint_from_osm(
    way_id=None, relation_id=None, url=None, *, target_crs=None, overpass_url=OVERPASS_URL,
    timeout_s=30.0,
):
    """Fetch one OpenStreetMap building footprint through the Overpass API.

    Parameters
    ----------
    way_id : int, optional
        OSM way ID. Supply exactly one of ``way_id``, ``relation_id`` or ``url``.
    relation_id : int, optional
        OSM multipolygon relation ID. Outer and inner member ways are assembled,
        so courtyards and multipart buildings are kept.
    url : str, optional
        An ``openstreetmap.org/way/<id>`` or ``/relation/<id>`` link.
    target_crs : str, optional
        Metric CRS to project into. Default: the UTM zone containing the building.
    overpass_url : str
        Overpass interpreter endpoint.
    timeout_s : float, default 30
        HTTP timeout in seconds.

    Returns
    -------
    GisFootprint
        The footprint with the element's tags as ``properties``.

    Raises
    ------
    ValueError
        Bad identifier, missing element or geometry that cannot be assembled.
    OSError
        The Overpass request fails or times out (``urllib.error.URLError``).
    ImportError
        ``pyproj`` is not installed.

    Notes
    -----
    Sends one HTTP POST to ``overpass_url``. Writes nothing. To work offline or
    reproduce a past import, save the Overpass JSON and use
    :func:`footprint_from_overpass`.
    """
    element_type, element_id = _osm_target(way_id, relation_id, url)
    from urllib.parse import urlencode
    from urllib.request import Request, urlopen

    query = f"[out:json][timeout:25];{element_type}({element_id});(._;>;);out body;"
    request = Request(
        overpass_url,
        data=urlencode({"data": query}).encode(),
        headers={"User-Agent": "epsm_core-gis"},
    )
    logger.info("Fetching OSM %s/%d via Overpass", element_type, element_id,
                extra={"epsm_event": "gis.osm.fetch.started",
                       "epsm_context": {"source_id": f"osm:{element_type}/{element_id}"}})
    with urlopen(request, timeout=timeout_s) as response:
        data = json.load(response)
    return footprint_from_overpass(
        data, **{f"{element_type}_id": element_id}, target_crs=target_crs
    )


def footprint_from_overpass(data, way_id=None, relation_id=None, *, target_crs=None):
    """Build one footprint from an Overpass API JSON response, offline.

    Parameters
    ----------
    data : Mapping or str or pathlib.Path
        Overpass ``out body`` JSON with the element and its nodes (and member ways),
        or a local file holding it.
    way_id, relation_id : int, optional
        The element to build. Supply exactly one.
    target_crs : str, optional
        As for :func:`footprint_from_osm`.

    Returns
    -------
    GisFootprint
        The footprint, with way tags merged under relation tags.

    Raises
    ------
    ValueError
        Missing element, an open way, or rings that do not form polygons.
    """
    element_type, element_id = _osm_target(way_id, relation_id, None)
    data, _ = _load_json(data)
    elements = data.get("elements") or []
    nodes = {e["id"]: (e["lon"], e["lat"]) for e in elements if e.get("type") == "node"}
    ways = {e["id"]: e for e in elements if e.get("type") == "way"}

    def way_line(way):
        missing = [n for n in way.get("nodes", []) if n not in nodes]
        if missing:
            raise ValueError(f"OSM way/{way['id']}: {len(missing)} nodes missing from response")
        return [nodes[n] for n in way["nodes"]]

    if element_type == "way":
        way = ways.get(element_id)
        if way is None:
            raise ValueError(f"OSM way/{element_id} is not in the response")
        coords = way_line(way)
        if len(coords) < 4 or coords[0] != coords[-1]:
            raise ValueError(f"OSM way/{element_id} is not a closed ring")
        polygon = _valid_polygon(Polygon(coords), f"OSM way/{element_id}")
        tags = dict(way.get("tags") or {})
    else:
        relation = next(
            (e for e in elements if e.get("type") == "relation" and e["id"] == element_id), None
        )
        if relation is None:
            raise ValueError(f"OSM relation/{element_id} is not in the response")
        rings = {"outer": [], "inner": []}
        member_tags = {}
        for member in relation.get("members", []):
            role = member.get("role") or "outer"
            if member.get("type") != "way" or role not in rings:
                continue
            way = ways.get(member["ref"])
            if way is None:
                raise ValueError(f"OSM relation/{element_id}: member way/{member['ref']} missing")
            rings[role].append(LineString(way_line(way)))
            if role == "outer" and not member_tags:
                member_tags = dict(way.get("tags") or {})
        if not rings["outer"]:
            raise ValueError(f"OSM relation/{element_id} has no outer ways")
        outer = unary_union(list(polygonize(linemerge(rings["outer"]))))
        inner = (
            unary_union(list(polygonize(linemerge(rings["inner"])))) if rings["inner"] else None
        )
        if outer.is_empty:
            raise ValueError(f"OSM relation/{element_id}: outer ways do not close into rings")
        polygon = _valid_polygon(
            outer.difference(inner) if inner is not None else outer,
            f"OSM relation/{element_id}",
        )
        tags = {**member_tags, **dict(relation.get("tags") or {})}
    source = f"osm:{element_type}/{element_id}"
    return _project([(polygon, tags, source)], "EPSG:4326", target_crs)[0]


@logged_operation("geometry.gis.ogr.load")
def footprints_from_file(path, *, layer=None, crs=None, target_crs=None, skip_invalid=False):
    """Read every footprint from a shapefile, GeoPackage or other OGR vector file.

    Parameters
    ----------
    path : str or pathlib.Path
        Local vector file. For a shapefile, its ``.dbf``, ``.shx`` and ``.prj``
        companions must sit next to it.
    layer : str or int, optional
        Layer to read from a multi-layer source; default the first.
    crs : str, optional
        Source CRS override; default the file's own CRS. A file without one needs it.
    target_crs, skip_invalid
        As for :func:`footprints_from_geojson`.

    Returns
    -------
    list of GisFootprint
        One per feature, in file order, all in the same CRS.

    Raises
    ------
    FileNotFoundError
        The file does not exist.
    ValueError
        No CRS, or a non-polygon feature (unless skipped).
    ImportError
        ``pyogrio`` or ``pyproj`` is not installed.

    Notes
    -----
    Reads the file through GDAL (``pyogrio``); writes nothing, no network calls.
    """
    try:
        from pyogrio.raw import read
    except ImportError as error:
        raise ImportError("Reading vector files requires epsm_core[gis] (pyogrio)") from error
    from shapely import from_wkb

    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Vector file not found: {path}")
    meta, _, geometries, fields = read(path, layer=layer)
    source_crs = crs or meta.get("crs")
    if not source_crs:
        raise ValueError(f"{path.name} has no CRS; supply crs=...")
    names = list(meta.get("fields", []))
    records = []
    for index, wkb in enumerate(geometries):
        properties = {name: _plain(values[index]) for name, values in zip(names, fields)}
        try:
            if wkb is None:
                raise ValueError("feature has no geometry")
            polygon = _check_polygon(from_wkb(wkb))
        except ValueError as error:
            if not skip_invalid:
                raise ValueError(f"{path.name} feature {index}: {error}") from error
            logger.warning("Skipping feature %d: %s", index, error,
                           extra={"epsm_event": "gis.feature.skipped",
                                  "epsm_context": {"source_id": f"{path.name}#feature/{index}"},
                                  "epsm_details": {"reason": str(error)}})
            continue
        records.append((polygon, properties, f"{path.name}#feature/{index}"))
    return _project(records, source_crs, target_crs)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _load_json(source):
    if isinstance(source, (str, Path)):
        path = Path(source)
        with open(path, encoding="utf-8") as stream:
            return json.load(stream), path.name
    if not isinstance(source, Mapping):
        raise TypeError("Expected a path or a GeoJSON/Overpass mapping")
    return source, "geojson"


def _osm_target(way_id, relation_id, url):
    if url is not None:
        match = re.search(r"(way|relation)/(\d+)", str(url))
        if not match:
            raise ValueError(f"Cannot read an OSM way or relation ID from {url!r}")
        kind, number = match.group(1), int(match.group(2))
        way_id, relation_id = (number, None) if kind == "way" else (None, number)
    if (way_id is None) == (relation_id is None):
        raise ValueError("Supply exactly one of way_id, relation_id or url")
    element_type, element_id = ("way", way_id) if way_id is not None else ("relation", relation_id)
    if isinstance(element_id, bool) or not isinstance(element_id, int) or element_id <= 0:
        raise ValueError(f"OSM {element_type} ID must be a positive integer")
    return element_type, element_id


def _polygon_from_mapping(geometry):
    if not geometry:
        raise ValueError("feature has no geometry")
    return _check_polygon(shapely_shape(geometry))


def _check_polygon(geometry):
    if geometry.geom_type not in ("Polygon", "MultiPolygon"):
        raise ValueError(f"expected Polygon or MultiPolygon, got {geometry.geom_type}")
    if geometry.is_empty:
        raise ValueError("geometry is empty")
    if geometry.has_z:
        raise ValueError("footprints must be two-dimensional; supply heights separately")
    return geometry


def _valid_polygon(geometry, label):
    if not geometry.is_valid:
        geometry = make_valid(geometry)
        if geometry.geom_type == "GeometryCollection":
            geometry = unary_union([g for g in geometry.geoms if g.area > 0])
    if geometry.geom_type not in ("Polygon", "MultiPolygon") or geometry.is_empty:
        raise ValueError(f"{label}: rings do not form a polygon")
    return geometry


def _plain(value):
    """Convert numpy scalars to plain Python values for read-only properties."""
    item = getattr(value, "item", None)
    return item() if callable(item) else value


def _project(records, source_crs, target_crs):
    """Project (polygon, properties, source) records into one metric CRS."""
    if not records:
        return []
    try:
        from pyproj import CRS, Transformer
        from pyproj.aoi import AreaOfInterest
        from pyproj.database import query_utm_crs_info
    except ImportError as error:
        raise ImportError("GIS coordinate handling requires epsm_core[gis] (pyproj)") from error
    source = CRS.from_user_input(source_crs)
    if target_crs is not None:
        target = CRS.from_user_input(target_crs)
    elif source.is_projected and _metric(source):
        target = source
    else:
        to_lonlat = Transformer.from_crs(source, "EPSG:4326", always_xy=True)
        west, south, east, north = unary_union([r[0] for r in records]).bounds
        lon, lat = to_lonlat.transform((west + east) / 2, (south + north) / 2)
        utm = query_utm_crs_info(
            datum_name="WGS 84",
            area_of_interest=AreaOfInterest(lon, lat, lon, lat),
        )
        if not utm:
            raise ValueError(f"No UTM zone found for lon {lon:.4f}, lat {lat:.4f}")
        target = CRS.from_epsg(utm[0].code)
    if not target.is_projected or not _metric(target):
        raise ValueError(f"target_crs must be a projected CRS in metres, got {target.name}")
    label = _crs_label(target)
    if source == target:
        project = None
    else:
        project = Transformer.from_crs(source, target, always_xy=True).transform
    footprints = []
    for polygon, properties, source_id in records:
        metric = (
            transform_coordinates(polygon, project, interleaved=False) if project else polygon
        )
        metric = _valid_polygon(metric, source_id)
        footprints.append(GisFootprint(metric, label, _crs_label(source), source_id, properties))
    logger.info("Read %d footprints into %s", len(footprints), label,
                extra={"epsm_event": "gis.footprints.read", "epsm_context": {"label": label},
                       "epsm_details": {"footprint_count": len(footprints)}})
    return footprints


def _metric(crs):
    return all(axis.unit_name in ("metre", "meter") for axis in crs.axis_info[:2])


def _crs_label(crs):
    code = crs.to_epsg()
    return f"EPSG:{code}" if code else crs.to_string()


def _positive(value, name, *, metres=False):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a positive finite number")
    if metres and isinstance(value, str):
        value = value.strip().removesuffix("m").strip()
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} must be a positive finite number, got {value!r}") from error
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} must be a positive finite number, got {value!r}")
    return number


def _resolve_height(properties, storeys, storey_height_m):
    def first(keys):
        for key in keys:
            if properties.get(key) not in (None, ""):
                return properties[key], key
        return None, None

    storeys_source = "caller"
    if storeys is None:
        storeys, storeys_source = first(LEVEL_KEYS)
        if storeys is None:
            raise ValueError("No storey count in the source: supply storeys=...")
    count = _positive(storeys, storeys_source if storeys_source != "caller" else "storeys")
    if not count.is_integer():
        raise ValueError(f"Storey count must be a whole number, got {storeys!r}")
    count = int(count)

    height_source = "caller"
    if storey_height_m is None:
        storey_height_m, height_source = first(STOREY_HEIGHT_KEYS)
    if storey_height_m is None:
        total, total_source = first(TOTAL_HEIGHT_KEYS)
        if total is None:
            raise ValueError("No height in the source: supply storey_height_m=...")
        storey_height_m = _positive(total, total_source, metres=True) / count
        height_source = f"{total_source} / storeys"
    height = _positive(
        storey_height_m, "storey_height_m" if height_source == "caller" else height_source,
        metres=True,
    )
    present = {
        key: properties[key]
        for key in (*LEVEL_KEYS, *STOREY_HEIGHT_KEYS, *TOTAL_HEIGHT_KEYS)
        if key in properties
    }
    return HeightEvidence(count, height, storeys_source, height_source, present)
