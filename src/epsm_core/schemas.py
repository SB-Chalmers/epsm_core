"""Versioned JSON Schemas for the data Core saves and exchanges.

Studio, Workflows and other tools read saved buildings and results without
importing Core. These schemas describe those formats, and each Core release
attaches them as release files (``epsm-core schemas <directory>``):

- ``building.schema.json``: saved buildings, ``Building.snapshot().to_dict()``
  (``epsm.building/8`` to ``epsm.building/10``).
- ``simulation-result.schema.json``: ``SimulationResult.to_dict()``
  (``epsm.simulation_result/1``), the same for every engine.
- ``scene.schema.json``: ``epsm.scene/1`` geometry handover.
- ``building-spec.schema.json``: the complete ``BuildingSpec`` engine input.

Sections owned by epsm_data (constructions, materials) are described as
objects; Data validates their contents when a building is loaded.

Examples
--------
>>> from epsm_core.schemas import building_schema
>>> building_schema()["properties"]["schema"]["enum"][-1]
'epsm.building/10'
"""

from __future__ import annotations

from pathlib import Path

from .io import write_json

__all__ = ["BUILDING_SCHEMAS", "SIMULATION_RESULT_SCHEMA", "building_schema",
           "simulation_result_schema", "validate", "write_schemas"]

DRAFT = "https://json-schema.org/draft/2020-12/schema"
BUILDING_SCHEMAS = tuple(f"epsm.building/{n}" for n in range(1, 11))
"""Saved-building schema identifiers Core reads; new snapshots use 8 to 10."""
SIMULATION_RESULT_SCHEMA = "epsm.simulation_result/1"
"""Identifier written by ``SimulationResult.to_dict()``."""

_ID = "https://github.com/SB-Chalmers/epsm_core/releases/download/v{version}/{name}"


def _models(models):
    from pydantic.json_schema import models_json_schema

    _, schema = models_json_schema([(model, "serialization") for model in models],
                                   ref_template="#/$defs/{model}")
    return schema.get("$defs", {})


def _ref(name):
    return {"$ref": f"#/$defs/{name}"}


def _nullable(schema):
    return {"anyOf": [schema, {"type": "null"}]}


def building_schema():
    """Return the JSON Schema for a saved Building.

    Returns
    -------
    dict
        A fresh Draft 2020-12 schema for ``Building.snapshot().to_dict()``.
        Geometry, facade, operation, context, provenance, ground, zone and
        HVAC sections use the exact Core input models. Elements carry their
        identities and quantities; their constructions are epsm_data objects.

    Examples
    --------
    >>> from epsm_core.schemas import building_schema
    >>> "elements" in building_schema()["required"]
    True
    """
    from ._version import __version__
    from .building import OperationProfile
    from .specs import (
        AirflowSpec,
        ContextSpec,
        DeliverySpec,
        FacadeSpec,
        FoundationSpec,
        GeometrySpec,
        GroundTemperatureSpec,
        ProvenanceSpec,
        RenewablesSpec,
        UnconditionedExchangeSpec,
        ZoneUseSpec,
    )

    defs = _models((GeometrySpec, FacadeSpec, OperationProfile, ContextSpec, ProvenanceSpec,
                    FoundationSpec, GroundTemperatureSpec, ZoneUseSpec,
                    UnconditionedExchangeSpec, AirflowSpec, DeliverySpec, RenewablesSpec))
    number = {"type": "number"}
    strings = {"type": "array", "items": {"type": "string"}}
    defs["Element"] = {
        "type": "object",
        "description": "One physical building element and its installed construction.",
        "required": ["identifier", "role", "area_m2", "construction"],
        "properties": {
            "identifier": {"type": "string", "minLength": 1},
            "role": {"type": "string"},
            "boundary": {"type": ["string", "null"]},
            "area_m2": number,
            "facade_id": {"type": ["string", "null"]},
            "part_id": {"type": ["string", "null"]},
            "storey": {"type": ["integer", "null"]},
            "elevation_m": {"type": ["number", "null"]},
            "component_ids": strings,
            "construction": {"type": ["object", "null"],
                             "description": "epsm_data element or window construction."},
        },
    }
    defs["Installation"] = {
        "type": "object",
        "description": "A product outside the layered envelope, such as ductwork or a heat pump.",
        "required": ["identifier", "product_id", "unit", "quantity", "occurrence_id"],
        "properties": {
            "identifier": {"type": "string", "minLength": 1},
            "product_id": {"type": "string", "minLength": 1},
            "description": {"type": "string"},
            "unit": {"enum": ["item", "m", "m2", "kW"]},
            "quantity": {"type": "number", "exclusiveMinimum": 0},
            "mass_kg": {"type": ["number", "null"]},
            "factor_refs": {"type": "object", "additionalProperties": {"type": "string"},
                            "description": "Factor database name to record identifier."},
            "host_element_ids": strings,
            "candidate_id": {"type": ["string", "null"]},
            "occurrence_id": {"type": "string", "minLength": 1},
        },
    }
    defs["HVACSystem"] = {
        "type": "object",
        "required": ["airflow", "delivery", "renewables", "equipment"],
        "properties": {
            "airflow": _ref("AirflowSpec"),
            "delivery": _ref("DeliverySpec"),
            "renewables": _ref("RenewablesSpec"),
            "equipment": {"type": "array", "items": {
                "type": "object", "required": ["identifier"],
                "properties": {"identifier": {"type": "string"}}}},
        },
    }
    return {
        "$schema": DRAFT,
        "$id": _ID.format(version=__version__, name="building.schema.json"),
        "title": "EPSM saved building",
        "description": "Building.snapshot().to_dict() from epsm_core. Lengths in metres, "
                       "areas in square metres, U-values in W/m2K.",
        "type": "object",
        "required": ["schema", "identifier", "geometry", "facade", "hvac", "operation",
                     "elements"],
        "properties": {
            "schema": {"enum": list(BUILDING_SCHEMAS)},
            "identifier": {"type": "string"},
            "preset": {"type": ["string", "null"]},
            "preset_revision": {"type": ["string", "null"]},
            "provenance": _ref("ProvenanceSpec"),
            "geometry": _nullable(_ref("GeometrySpec")),
            "construction_set": {"type": ["object", "null"],
                                 "description": "epsm_data construction set."},
            "facade": _nullable(_ref("FacadeSpec")),
            "hvac": _nullable(_ref("HVACSystem")),
            "operation": _nullable(_ref("OperationProfile")),
            "zone_uses": {"type": "array", "items": _ref("ZoneUseSpec")},
            "unconditioned_exchange": {"type": "array",
                                       "items": _ref("UnconditionedExchangeSpec")},
            "foundation": {"type": ["object", "null"],
                           "description": "FoundationSpec fields that were set."},
            "ground_temperature": {"type": ["object", "null"],
                                   "description": "GroundTemperatureSpec fields that were set."},
            "thermal_bridge_uplift_fraction": {"type": ["number", "null"]},
            "thermal_bridge_delta_u_w_m2k": {"type": ["number", "null"]},
            "load_reference_area_m2": {"type": ["number", "null"]},
            "load_reference_area_policy": {"enum": ["conditioned_floor_area", None]},
            "context": _ref("ContextSpec"),
            "elements": {"type": "array", "items": _ref("Element")},
            "installations": {"type": "array", "items": _ref("Installation")},
            "construction_year": {"type": "integer"},
        },
        "additionalProperties": False,
        "$defs": defs,
    }


def simulation_result_schema():
    """Return the JSON Schema for ``SimulationResult.to_dict()``.

    Returns
    -------
    dict
        A fresh Draft 2020-12 schema. Hourly series are arrays of numbers in
        the units given by ``units``; values that were not finite are null.

    Examples
    --------
    >>> from epsm_core.schemas import simulation_result_schema
    >>> simulation_result_schema()["properties"]["schema"]["const"]
    'epsm.simulation_result/1'
    """
    from ._version import __version__

    series = {"type": "array", "items": {"type": ["number", "null"]}}
    return {
        "$schema": DRAFT,
        "$id": _ID.format(version=__version__, name="simulation-result.schema.json"),
        "title": "EPSM simulation result",
        "description": "SimulationResult.to_dict() from any EPSM engine.",
        "type": "object",
        "required": ["schema", "run_id", "scalars", "hourly", "units", "diagnostics",
                     "artifacts", "time_axis"],
        "properties": {
            "schema": {"const": SIMULATION_RESULT_SCHEMA},
            "run_id": {"type": "string", "minLength": 1},
            "scalars": {"type": "object", "additionalProperties": {"type": ["number", "null"]}},
            "hourly": {"type": "object", "additionalProperties": series},
            "units": {"type": "object", "additionalProperties": {"type": "string"}},
            "diagnostics": {"type": "object"},
            "artifacts": {"type": "object", "additionalProperties": {"type": "string"}},
            "time_axis": {"anyOf": [
                {"type": "array", "items": {"type": "string",
                                            "pattern": r"^\d{4}-\d{2}-\d{2}T\d{2}"}},
                {"type": "null"}]},
        },
        "additionalProperties": False,
    }


def validate(data, schema):
    """Validate JSON data against one of these schemas.

    Parameters
    ----------
    data : dict
        Decoded JSON, such as ``building.snapshot().to_dict()``.
    schema : dict
        A schema from this module.

    Raises
    ------
    jsonschema.ValidationError
        The data does not match the schema.
    """
    from jsonschema import Draft202012Validator

    Draft202012Validator(schema).validate(data)


def write_schemas(directory):
    """Write every published schema into a directory.

    Parameters
    ----------
    directory : path-like
        Created if missing. Existing files of the same names are replaced.

    Returns
    -------
    list of pathlib.Path
        The files written.
    """
    from .scene import scene_schema
    from .specs import BuildingSpec

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    spec = BuildingSpec.model_json_schema()
    spec.setdefault("$schema", DRAFT)
    files = {
        "building.schema.json": building_schema(),
        "simulation-result.schema.json": simulation_result_schema(),
        "scene.schema.json": scene_schema(),
        "building-spec.schema.json": spec,
    }
    written = []
    for name, schema in files.items():
        path = directory / name
        write_json(path, schema, sort_keys=True, final_newline=True)
        written.append(path)
    return written
