# File: resolved.py
# Purpose: Expose immutable shared geometry, assignments and operation inputs.
# SPDX-License-Identifier: MIT
# License: MIT; see the project-root LICENSE.
# Date created: 2026-10-14

"""Portable read-only resolved inputs built by Core's existing pipeline.

The working graph stays private and mutable. This view retains nominal physical
constructions, prior to solver-specific bridge adjustments, Kiva floor merging,
internal-mass splitting. Coordinates retain the translated and rotated metric
scene from the shared pipeline. No engine is initialized.
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from types import MappingProxyType
from typing import Mapping, NamedTuple

from .building import Building, BuildingSnapshot, _element_records
from .constructions import surface_construction_reversed
from .pipeline import GeometryCache, resolve_geometry
from .specs import BuildingSpec, ClimateSpec
from .weather import Weather
from .zone_inputs import resolve_zone_operations


def _freeze(value):
    """Read-only view of parsed JSON, whose containers are plain dicts and lists."""
    kind = type(value)
    if kind is dict:
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if kind is list:
        return tuple(map(_freeze, value))
    return value


def _canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


SCHEMA = "epsm.resolved_building/2"
_SCHEMAS = ("epsm.resolved_building/1", SCHEMA)


@dataclass(frozen=True)
class ResolvedBuildingInput:
    """Immutable JSON-backed view of resolved Core inputs.

    ``data`` and the record properties expose recursively read-only mappings and
    tuples. ``to_dict()`` creates a detached writable export. Surface names are
    scoped to the source and recorded panelization setting; physical owner IDs
    and logical-window IDs remain distinct from thermal face/pane names.

    Schema ``epsm.resolved_building/2`` stores each distinct use specification,
    with its hourly schedules, once under ``uses``, keyed by a content ID
    (``use-`` and the first 16 hex digits of the SHA-256 of its canonical JSON).
    Zones and ``operations`` refer to it by that ID. The ``zones`` and
    ``operations`` properties put the use back in place (``operation``, ``use``
    and ``common_use``) and add the ID (``operation_id``, ``use_id`` and
    ``common_use_id``), so readers of schema 1 keep working; ``data`` and
    ``to_dict()`` give the stored form. Schema 1 inputs are still read.
    """

    _json: str

    @classmethod
    def from_dict(cls, data: dict) -> ResolvedBuildingInput:
        """Capture a detached portable view with an explicit format version."""
        if data.get("schema") not in _SCHEMAS:
            raise ValueError("Unsupported resolved Building input schema")
        if data["schema"] == SCHEMA:
            uses = data.get("uses")
            if not isinstance(uses, Mapping):
                raise ValueError("Resolved Building input schema 2 needs a uses table")
            for identity, use in uses.items():
                if identity != _use_id(_canonical_json(use)):
                    raise ValueError(f"Resolved use {identity} disagrees with its content")
            refs = [zone.get("operation") for zone in data["zones"].values()]
            refs += [data["operations"].get("use"), data["operations"].get("common_use")]
            if any(ref is not None and ref not in uses for ref in refs):
                raise ValueError("Resolved Building input refers to an unknown use")
        return cls(_canonical_json(data))

    @classmethod
    def _from_shared(cls, shared, data):
        """``from_dict`` where each ``shared`` token string stands for its JSON text.

        Gives exactly the text ``from_dict`` would: canonical JSON of a value
        does not depend on where it sits, so each value is encoded once.
        """
        text = _canonical_json(data)
        for token, value in shared.items():
            text = text.replace(_canonical_json(token), value)
        return cls(text)

    @cached_property
    def data(self) -> Mapping:
        return _freeze(json.loads(self._json))

    def __getstate__(self):
        # Only the portable JSON is serialized; the immutable parsed views can
        # be rebuilt lazily and contain MappingProxyType objects.
        return {"_json": self._json}

    def __setstate__(self, state):
        object.__setattr__(self, "_json", state["_json"])

    def to_dict(self) -> dict:
        """Return a new nested writable tree without modifying this view."""
        return json.loads(self._json)

    @property
    def source_id(self):
        return self.data["source_id"]

    @property
    def source_kind(self):
        return self.data["source_kind"]

    @property
    def source_snapshot_id(self):
        return self.data["source_snapshot_id"]

    @property
    def source_spec_hash(self):
        return self.data["source_spec_hash"]

    @property
    def geometry(self):
        return self.data["geometry"]

    @property
    def climate(self):
        return self.data["climate"]

    @property
    def surfaces(self):
        return self.data["surfaces"]

    @property
    def openings(self):
        return self.data["openings"]

    @property
    def uses(self):
        """Distinct use specifications by content ID; empty for schema 1."""
        return self.data.get("uses", MappingProxyType({}))

    @cached_property
    def zones(self):
        """Zones, each with its use in place as ``operation`` and its ``operation_id``."""
        zones = self.data["zones"]
        if self.data["schema"] != SCHEMA:
            return zones
        uses = self.uses
        return MappingProxyType({
            name: MappingProxyType({**zone, "operation_id": zone["operation"],
                                    "operation": uses.get(zone["operation"])})
            for name, zone in zones.items()
        })

    @property
    def internal_mass(self):
        return self.data["internal_mass"]

    @cached_property
    def operations(self):
        """Building-level operation inputs, with ``use`` and ``common_use`` in place."""
        operations = self.data["operations"]
        if self.data["schema"] != SCHEMA:
            return operations
        uses = self.uses
        return MappingProxyType({
            **operations,
            "use_id": operations["use"], "use": uses[operations["use"]],
            "common_use_id": operations["common_use"],
            "common_use": uses.get(operations["common_use"]),
        })

    @property
    def boundaries(self):
        return self.data["boundaries"]

    @property
    def shading(self):
        return self.data["shading"]

    @property
    def physical_elements(self):
        return self.data["physical_elements"]

    @property
    def logical_window_count(self):
        return len({opening["logical_window"] for opening in self.openings})

    def __repr__(self):
        return f"ResolvedBuildingInput(characters={len(self._json)})"


def _use_id(text):
    """Content ID of a use specification's canonical JSON."""
    return "use-" + hashlib.sha256(text.encode()).hexdigest()[:16]


def _resolve(spec: BuildingSpec, *, geometry_cache=None) -> ResolvedBuildingInput:
    # Revalidate a detached copy: frozen Pydantic fields can contain mutable maps.
    spec = BuildingSpec.model_validate(spec.model_dump())
    resolved = resolve_geometry(spec, panelize=True, cache=geometry_cache)
    return _resolved_input(spec, resolved)


def _resolved_input(spec, resolved, *, snapshot=None, physical=None, owners=None):
    """Export already validated, caller-owned preparation without resolving it again."""
    graph = resolved.graph
    unknown_surfaces = set(spec.surface_constructions) - {face.name for face in graph.surfaces}
    if unknown_surfaces:
        raise ValueError(f"Unknown surface construction targets: {sorted(unknown_surfaces)}")
    if set(spec.internal_mass_constructions) - {mass["name"] for mass in graph.internal_mass}:
        raise ValueError("Unknown physical internal-mass construction targets")
    if owners is None:
        owners = {"surfaces": {}, "internal_mass": {}, "openings": {}}
    opening_areas = defaultdict(float)
    for opening in resolved.openings:
        opening_areas[opening.parent] += opening.area
    surfaces = []
    for face in graph.surfaces:
        role = face.construction.removesuffix("_reverse").removeprefix("unconditioned_")
        assembly = spec.surface_constructions.get(face.name, getattr(spec.envelope, role, None))
        owner = owners["surfaces"].get(face.name)
        surfaces.append({
            "name": face.name, "zone": face.zone, "kind": face.kind,
            "vertices": face.vertices, "part_id": face.part_id, "facade_id": face.facade_id,
            "storey": face.storey, "cell_kind": face.cell_kind,
            "boundary": face.boundary, "adjacent": face.adjacent,
            "construction_role": face.construction, "reverse": surface_construction_reversed(face, spec.surface_constructions),
            "construction": assembly.model_dump(mode="json") if assembly is not None else None,
            "physical_element_id": owner.identifier if owner is not None else None,
            "physical_component_ids": owner.component_ids if owner is not None else (),
            "gross_area_m2": face.area, "opening_area_m2": opening_areas[face.name],
            "net_area_m2": face.area - opening_areas[face.name],
        })
    openings = []
    for opening in resolved.openings:
        owner = owners["openings"].get(opening.name)
        glazing = spec.facade.value_for("glazing", opening.metadata["facade_id"], opening.metadata["storey"])
        openings.append({
            "name": opening.name, "parent": opening.parent, "vertices": opening.vertices,
            "area_m2": opening.area, "logical_window": opening.metadata["logical_window"],
            "logical_vertices": opening.metadata.get("logical_vertices"), "metadata": opening.metadata,
            "construction": glazing.model_dump(mode="json"),
            "physical_element_id": owner.identifier if owner is not None else None,
        })
    internal_mass = []
    for mass in graph.internal_mass:
        owner = owners["internal_mass"].get(mass["name"])
        assembly = spec.internal_mass_constructions.get(mass["name"], spec.envelope.wall
                    if mass.get("physical_boundary") == "Internal" else spec.envelope.intermediate_floor)
        internal_mass.append({**mass, "construction": assembly.model_dump(mode="json"),
                              "physical_element_id": owner.identifier if owner is not None else None,
                              "physical_component_ids": owner.component_ids if owner is not None else ()})
    _, operations, _ = resolve_zone_operations(spec, graph.zones)
    # Hourly use schedules are large and one use usually serves every zone:
    # store each distinct use once, under an ID from its content. Equal uses are
    # often different objects, so compare before encoding (a C tuple compare).
    seen = []  # (use, id)
    shared = {}

    def use_json(use):
        for other, identity in seen:
            if other is use or other == use:
                break
        else:
            text = _canonical_json(use.model_dump(mode="json"))
            identity = _use_id(text)
            shared[f"\x00use:{identity}"] = text
        seen.append((use, identity))
        return identity

    zones = {}
    for name, zone in graph.zones.items():
        operation = operations.get(name)
        basis = operation.load_reference_area_basis if operation is not None else None
        if physical is not None and basis == "explicit" and physical.load_reference_area_policy is not None:
            basis = physical.load_reference_area_policy
        zones[name] = {**zone,
            "operation": use_json(operation.use) if operation is not None else None,
            "airflow": operation.airflow.model_dump(mode="json") if operation is not None else None,
            "load_reference_area_m2": operation.load_reference_area_m2 if operation is not None else None,
            "load_reference_area_basis": basis,
            "operation_sources": [assignment.source for assignment in operation.assignments]
                                 if operation is not None else [],
            "operation_references": [assignment.model_dump(mode="json") for assignment in operation.assignments]
                                    if operation is not None else [],
            "unconditioned_exchange": [exchange.model_dump(mode="json") for exchange in spec.unconditioned_exchange
                                       if not zone["conditioned"] and exchange.zone_kind == zone.get("physical_zone_kind")],
        }
    source_hash = spec.physical_hash()
    # The operations block below adds the building-level uses before ``uses``
    # is filled in from ``shared``.
    operations_block = {
        "use": use_json(spec.use), "airflow": spec.airflow.model_dump(mode="json"),
        "common_use": use_json(spec.common_use) if spec.common_use is not None else None,
    }
    return ResolvedBuildingInput._from_shared(shared, {
        "schema": SCHEMA, "panelize": True,
        "uses": {token.removeprefix("\x00use:"): token for token in shared},
        "source_id": snapshot.sha256 if snapshot is not None else source_hash,
        "source_kind": "building_snapshot" if snapshot is not None else "building_spec",
        "source_snapshot_id": snapshot.sha256 if snapshot is not None else None,
        "source_spec_hash": source_hash, "identifier": spec.identifier,
        "climate": spec.climate.model_dump(mode="json"),
        "provenance": spec.provenance.model_dump(mode="json"),
        "authoring": {"preset": physical.preset, "preset_revision": physical.preset_revision}
                     if physical is not None else None,
        "geometry": {**spec.geometry.model_dump(mode="json"),
                     "origin_m": resolved.origin, "orientation_deg": spec.geometry.orientation_deg,
                     "coordinate_frame": "local_metric_after_scene_rotation",
                     "local_footprints": [polygon.__geo_interface__ for polygon in resolved.polygons]},
        "surfaces": surfaces, "openings": openings, "zones": zones,
        "internal_mass": internal_mass, "shading": resolved.shading,
        "facades": resolved.facades,
        "physical_elements": _element_records(physical.elements) if physical is not None else [],
        "boundaries": {"foundation": spec.envelope.foundation.model_dump(mode="json"),
                       "ground_temperature": spec.envelope.ground_temperature.model_dump(mode="json")
                                             if spec.envelope.ground_temperature is not None else None,
                       "thermal_bridge_uplift_fraction": spec.envelope.thermal_bridge_uplift_fraction,
                       **({"thermal_bridge_delta_u_w_m2k": spec.envelope.thermal_bridge_delta_u_w_m2k}
                          if spec.envelope.thermal_bridge_delta_u_w_m2k is not None else {})},
        "operations": {
            **operations_block,
            "common_airflow": spec.common_airflow.model_dump(mode="json") if spec.common_airflow is not None else None,
            "zone_uses": [assignment.model_dump(mode="json") for assignment in spec.zone_uses],
            "unconditioned_exchange": [exchange.model_dump(mode="json") for exchange in spec.unconditioned_exchange],
            "load_reference_area_m2": spec.load_reference_area_m2,
            "load_reference_area_basis": physical.load_reference_area_basis if physical is not None else
                                         "explicit" if spec.load_reference_area_m2 is not None else "conditioned_floor_area_default",
            "load_reference_area_policy": physical.load_reference_area_policy if physical is not None else None,
            "delivery": spec.delivery.model_dump(mode="json"), "renewables": spec.renewables.model_dump(mode="json"),
        },
    })


def resolve_building(spec: BuildingSpec, *, geometry_cache=None) -> ResolvedBuildingInput:
    """Resolve an already validated spec without reading weather or initializing an engine.

    Reuses Core topology, openings, physical assignment overrides and operation
    selection. The source identity is the spec's physical hash; physical Building
    convenience methods instead retain their exact authoring snapshot identity.
    """
    return _resolve(spec, geometry_cache=geometry_cache)


def resolve_snapshot(snapshot: BuildingSnapshot, weather, *, geometry_cache=None) -> ResolvedBuildingInput:
    """Resolve an authoring snapshot with explicitly supplied Weather or ClimateSpec.

    Conversion requires complete authoring inputs. Passing a weather-file path
    retains the existing explicit weather-inspection behavior of ``to_spec``;
    already inspected Weather or ClimateSpec performs no file access here.
    """
    return resolve_snapshot_inputs(snapshot, weather, geometry_cache=geometry_cache).resolved


class ResolvedSnapshotInputs(NamedTuple):
    """One snapshot's validated specification, read-only view and physical Building.

    ``spec`` and ``building`` are caller-owned working inputs; their nested maps
    may be mutable. Edits cannot alter the source snapshot or another call.
    ``resolved`` remains the detached immutable, portable inspection view.
    """

    spec: BuildingSpec
    resolved: ResolvedBuildingInput
    building: Building


def resolve_snapshot_inputs(snapshot: BuildingSnapshot, weather: Weather | ClimateSpec | str | Path,
                            *, geometry_cache: GeometryCache | None = None,
                            engine: str | None = None) -> ResolvedSnapshotInputs:
    """Prepare one physical snapshot for consumers needing both spec and geometry.

    Parameters
    ----------
    snapshot : BuildingSnapshot
        Retained physical inputs and their original provenance. They are not changed.
    weather : Weather, ClimateSpec or path-like
        Explicit weather selection. Weather and ClimateSpec require no file I/O
        here; a path is inspected as in ``Building.to_spec``.
    geometry_cache : GeometryCache, optional
        Caller-owned geometry reuse. The first cached lookup fingerprints Core
        sources once per process; restart after editing code.
    engine : str, optional
        Engine-specific readiness rules, ``epsm_rc`` or ``energyplus``.

    Returns
    -------
    ResolvedSnapshotInputs
        Caller-owned validated specification and physical Building, plus a
        detached read-only resolved view with metric geometry and original units.

    Raises
    ------
    TypeError
        The supplied snapshot is not a BuildingSnapshot.
    ValueError
        Physical inputs are incomplete, invalid or unsupported for the engine.

    Notes
    -----
    Reconstructs the physical Building, checks readiness, validates its
    specification and resolves geometry once. No engine is started. The caller
    can wrap this and subsequent calculations in
    ``epsm_core.specs.schedules.hourly_schedule_scope`` to share schedule expansion.
    """
    if not isinstance(snapshot, BuildingSnapshot):
        raise TypeError("snapshot must be a BuildingSnapshot")
    from .building_adapter import _prepare_spec

    physical = snapshot.to_building()
    spec, geometry, owners = _prepare_spec(physical, weather, geometry_cache=geometry_cache,
                                           engine=engine)
    resolved = _resolved_input(spec, geometry, snapshot=snapshot, physical=physical, owners=owners)
    return ResolvedSnapshotInputs(spec, resolved, physical)
