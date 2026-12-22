"""Gradual physical building authoring with shared EPSM Data constructions.

``Building()`` preserves missing inputs; select a named preset explicitly.
``Building.empty()`` and ``Building.from_footprint()`` do not fill missing physics.
Catalogue objects are copied on assignment; runtime results are never snapshotted.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Literal
from uuid import UUID, uuid4

from epsm_data import HVACTemplate
from epsm_data.catalogue import construction_set_from_dict, construction_set_to_dict
from epsm_data.domain import ConstructionSet, Element, WindowElement
from epsm_data.domain.enums import BuildingElement as ElementRole
from pydantic import TypeAdapter, ValidationError

from epsm_core._logging import operation as logged_operation

from ._representation import bounded_summary
from .inventory import MaterialFlows, material_inventory
from .specs import (
    AirflowSpec,
    ContextSpec,
    DeliverySpec,
    FacadeSpec,
    Footprint,
    FoundationSpec,
    GainPartitionSpec,
    GeometrySpec,
    GlazingSpec,
    GroundTemperatureSpec,
    ProvenanceSpec,
    RenewablesSpec,
    SourceRecord,
    UnconditionedExchangeSpec,
    UseSpec,
    ZoneUseSpec,
)
from .specs.base import Fraction, Nonnegative, Positive
from .specs.physics import (
    _validate_airflow_properties,
    _validate_delivery_properties,
    _validate_hvac_properties,
    _validate_operation_hvac,
)

logger = logging.getLogger(__name__)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _copy_construction(value):
    return construction_set_from_dict(construction_set_to_dict(value))


def _encode_element(value):
    if value is None:
        return None
    return construction_set_to_dict(ConstructionSet(
        version_id=UUID(int=0), elements={value.application: value}))


def _decode_element(value):
    return next(iter(construction_set_from_dict(value).elements.values())) if value else None


class OperationProfile(UseSpec):
    """Validated occupancy, gains and thermostat schedules for gradual authoring."""

    def with_changes(self, **changes):
        return self.updated(**changes)

    def __repr__(self):
        return bounded_summary(type(self).__name__, category=self.occupancy_category,
                               occupants_per_m2=self.occupant_density_per_m2,
                               equipment_w_m2=self.equipment_gain_w_m2)

    __str__ = __repr__


@dataclass(frozen=True)
class InputAssignmentReport:
    """Applied physical inputs, retained choices and supplied roles without targets.

    Construction paths identify physical elements, for example
    ``construction:main.ground_floor``. Section paths name the supplied argument.
    This report describes assignment only; use ``Building.readiness()`` for
    remaining simulation requirements. ``to_dict()`` returns detached plain data.
    """

    applied: tuple[str, ...] = ()
    replaced: tuple[str, ...] = ()
    retained: tuple[str, ...] = ()
    unmatched: tuple[str, ...] = ()

    def __post_init__(self):
        for name in ("applied", "replaced", "retained", "unmatched"):
            object.__setattr__(self, name, tuple(getattr(self, name)))

    def to_dict(self):
        """Return assignment paths without sharing mutable report state."""
        return {name: list(getattr(self, name))
                for name in ("applied", "replaced", "retained", "unmatched")}

    def __repr__(self):
        return bounded_summary(type(self).__name__, applied=len(self.applied),
                               replaced=len(self.replaced), retained=len(self.retained),
                               unmatched=len(self.unmatched))

    __str__ = __repr__


@dataclass(frozen=True)
class Equipment:
    """One installed product with a known count and optional external factor references."""

    identifier: str
    product_id: str
    count: float = 1
    description: str = ""
    factor_refs: tuple[tuple[str, str], ...] = ()
    occurrence_id: str = field(default_factory=lambda: str(uuid4()))

    def __post_init__(self):
        if not self.identifier or not self.product_id or not math.isfinite(self.count) or self.count <= 0:
            raise ValueError("Equipment requires identities and a finite positive count")
        refs = self.factor_refs.items() if hasattr(self.factor_refs, "items") else self.factor_refs
        object.__setattr__(self, "factor_refs", tuple((str(k), str(v)) for k, v in refs))

    def to_dict(self):
        return {"identifier": self.identifier, "product_id": self.product_id, "count": self.count,
                "description": self.description, "factor_refs": dict(self.factor_refs),
                "occurrence_id": self.occurrence_id}

    def __repr__(self):
        return bounded_summary(type(self).__name__, identifier=self.identifier,
                               product=self.product_id, count=self.count)

    __str__ = __repr__


@dataclass(frozen=True)
class Installation:
    """One installed product outside the layered envelope, such as ductwork or glazing.

    ``quantity`` is in ``unit`` (item, m, m2, or kW of rated capacity for heat
    generators). Mass is stated, never inferred;
    ``host_element_ids`` name the physical elements the product is fitted to.
    """

    identifier: str
    product_id: str
    description: str
    unit: str
    quantity: float
    mass_kg: float | None = None
    factor_refs: tuple[tuple[str, str], ...] = ()
    host_element_ids: tuple[str, ...] = ()
    candidate_id: str | None = None
    occurrence_id: str = field(default_factory=lambda: str(uuid4()))

    def __post_init__(self):
        if not self.identifier or not self.product_id or not self.occurrence_id:
            raise ValueError("Installations require identities")
        if self.unit not in {"item", "m", "m2", "kW"}:
            raise ValueError("Installation unit must be item, m, m2 or kW")
        if not math.isfinite(self.quantity) or self.quantity <= 0:
            raise ValueError("Installation quantity must be finite and positive")
        if self.mass_kg is not None and (not math.isfinite(self.mass_kg) or self.mass_kg < 0):
            raise ValueError("Installation mass must be finite and nonnegative")
        refs = self.factor_refs.items() if hasattr(self.factor_refs, "items") else self.factor_refs
        object.__setattr__(self, "factor_refs", tuple((str(k), str(v)) for k, v in refs))
        object.__setattr__(self, "host_element_ids", tuple(self.host_element_ids))

    @property
    def family(self):
        """Product family: the part of ``product_id`` before the first dot."""
        return self.product_id.split(".", 1)[0]

    def to_dict(self):
        return {"identifier": self.identifier, "product_id": self.product_id,
                "description": self.description, "unit": self.unit, "quantity": self.quantity,
                "mass_kg": self.mass_kg, "factor_refs": dict(self.factor_refs),
                "host_element_ids": list(self.host_element_ids),
                "candidate_id": self.candidate_id, "occurrence_id": self.occurrence_id}

    def __repr__(self):
        return bounded_summary(type(self).__name__, identifier=self.identifier,
                               product=self.product_id, quantity=self.quantity, unit=self.unit)

    __str__ = __repr__


@dataclass(frozen=True)
class MeasureQuantities:
    """Quantities resolved for one catalogue measure in a stage.

    ``drivers`` are epsm_data ``QuantityDriver`` values that cost rates and
    products use. ``effects`` record how a measure was scaled (for example the
    renovated envelope share behind a sealing reduction); nothing is priced on them.
    """

    measure_id: str
    candidate_id: str
    measure_type: str
    drivers: tuple[tuple[str, float], ...]
    effects: tuple[tuple[str, float], ...] = ()

    def __post_init__(self):
        from epsm_data.contract import QuantityDriver

        for name in ("drivers", "effects"):
            value = getattr(self, name)
            items = value.items() if hasattr(value, "items") else value
            values = tuple((str(k), float(v)) for k, v in items)
            if any(not math.isfinite(v) for _, v in values):
                raise ValueError(f"Quantity {name} must be finite")
            object.__setattr__(self, name, values)
        unknown = {k for k, _ in self.drivers} - {d.value for d in QuantityDriver}
        if unknown:
            raise ValueError(f"Unknown quantity drivers: {sorted(unknown)}")
        if any(v < 0 for _, v in self.drivers):
            raise ValueError("Quantity drivers must be nonnegative")

    def to_dict(self):
        return {"measure_id": self.measure_id, "candidate_id": self.candidate_id,
                "measure_type": self.measure_type, "drivers": dict(self.drivers),
                "effects": dict(self.effects)}

    @classmethod
    def from_dict(cls, data):
        return cls(**data)


@dataclass(frozen=True, repr=False)
class HVACTemplateResolution:
    """Validated loaded template inputs and explicit unresolved system requirements.

    ``hvac`` is None until supplied/previous inputs form a complete system.
    ``values`` is read-only; ``to_dict`` returns a writable detached export.
    Resolving/inspecting these values reads no catalogue, file or service.
    """

    template_id: str
    _values_json: str
    hvac: HVACSystem | None
    requirements: tuple[str, ...]
    source_references: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def values(self):
        from .standards import _freeze

        return _freeze(json.loads(self._values_json))

    def to_dict(self):
        return {"template_id": self.template_id, "values": json.loads(self._values_json),
                "hvac": self.hvac.to_dict() if self.hvac is not None else None,
                "requirements": list(self.requirements),
                "source_references": list(self.source_references), "notes": list(self.notes)}

    def __repr__(self):
        return bounded_summary(type(self).__name__, template=self.template_id,
                               complete=self.hvac is not None, requirements=len(self.requirements))

    __str__ = __repr__


@dataclass(frozen=True)
class HVACSystem:
    """Explicit airflow, energy delivery and renewable equipment configuration."""

    airflow: AirflowSpec
    delivery: DeliverySpec = DeliverySpec()
    renewables: RenewablesSpec = RenewablesSpec()
    equipment: tuple[Equipment, ...] = ()

    def __post_init__(self):
        for name, kind in (("airflow", AirflowSpec), ("delivery", DeliverySpec),
                           ("renewables", RenewablesSpec)):
            value = getattr(self, name)
            object.__setattr__(self, name, kind.model_validate(
                value.model_dump() if isinstance(value, kind) else value))
        equipment = tuple(Equipment(**e.to_dict()) if isinstance(e, Equipment)
                          else Equipment(**e) for e in self.equipment)
        if len({e.identifier for e in equipment}) != len(equipment):
            raise ValueError("Installed equipment identifiers must be unique")
        object.__setattr__(self, "equipment", equipment)

    def with_changes(self, **changes):
        return replace(self, **changes)

    def __repr__(self):
        return bounded_summary(type(self).__name__, equipment=len(self.equipment),
                               heating=self.delivery.heating is not None,
                               ventilation_l_s_m2=self.airflow.mechanical_vent_l_s_m2)

    __str__ = __repr__

    def to_dict(self):
        return {**{name: getattr(self, name).model_dump(mode="json")
                   for name in ("airflow", "delivery", "renewables")},
                "equipment": [e.to_dict() for e in self.equipment]}

    @classmethod
    def from_template(cls, template, *, previous=None):
        """Return a complete template system, raising if inputs remain unresolved.

        Use ``resolve_template`` to inspect legitimate partial templates. Both
        routes validate every supplied section through the same implementation.
        """
        result = cls.resolve_template(template, previous=previous)
        if result.hvac is None:
            raise ValueError("HVAC template missing inputs: " + ", ".join(result.requirements))
        return result.hvac

    @classmethod
    def resolve_template(cls, template, *, previous=None):
        """Validate a loaded Data template without inventing missing HVAC choices.

        Independently check airflow, delivery, renewable and equipment inputs.
        Invalid supplied fields/known contradictions raise even when another
        section is incomplete. ``previous`` explicitly supplies retained values;
        neither object is changed. Unknown top-level/section keys are rejected.
        Returns HVACTemplateResolution with an optional complete system and
        missing field paths. This performs no I/O or source selection.
        """
        if not isinstance(template, HVACTemplate):
            raise TypeError("template must be an EPSM Data HVACTemplate")
        if previous is not None and not isinstance(previous, cls):
            raise TypeError("previous must be an HVACSystem")
        data = template.to_dict()["values"]
        if set(data) - {"airflow", "delivery", "renewables", "equipment"}:
            raise ValueError("Unknown HVAC template section")
        values = previous.to_dict() if previous is not None else {}
        for name in ("airflow", "delivery", "renewables"):
            if name in data:
                if not isinstance(data[name], dict):
                    raise ValueError(f"{name} must be a mapping")
                if name == "delivery":
                    data[name] = {key: {**values.get(name, {}).get(key, {}), **value}
                                  if isinstance(value, dict) and isinstance(values.get(name, {}).get(key), dict)
                                  else value for key, value in data[name].items()}
                values[name] = {**values.get(name, {}), **data[name]}
        requirements = []
        if "equipment" in data:
            if not isinstance(data["equipment"], list):
                raise ValueError("equipment must be a sequence of product records")
            equipment = {e["identifier"]: e for e in values.get("equipment", ())}
            seen = set()
            for index, record in enumerate(data["equipment"]):
                if not isinstance(record, dict) or set(record) - set(Equipment.__dataclass_fields__):
                    raise ValueError("Unknown or invalid equipment fields")
                for name in ("identifier", "product_id"):
                    if name in record and (not isinstance(record[name], str) or not record[name].strip()):
                        raise ValueError(f"Equipment {name} must be nonempty text")
                if "count" in record:
                    try:
                        record["count"] = float(record["count"])
                    except (TypeError, ValueError) as error:
                        raise ValueError("Equipment count must be finite and positive") from error
                    if not math.isfinite(record["count"]) or record["count"] <= 0:
                        raise ValueError("Equipment count must be finite and positive")
                identifier = record.get("identifier")
                if identifier is not None and identifier in seen:
                    raise ValueError("Supplied equipment identifiers must be unique")
                seen.add(identifier)
                merged = {**equipment.get(identifier, {}), **record}
                missing = [name for name in ("identifier", "product_id") if name not in merged]
                requirements.extend(f"equipment.{index}.{name}" for name in missing)
                if "product_id" in record and "occurrence_id" not in record:
                    merged.pop("occurrence_id", None)
                check = dict(merged)
                if isinstance(check.get("factor_refs"), dict):
                    check["factor_refs"] = tuple(check["factor_refs"].items())
                try:
                    TypeAdapter(Equipment).validate_python(check)
                except ValidationError as error:
                    if any(item["type"] != "missing" or item["loc"] not in {("identifier",), ("product_id",)}
                           for item in error.errors()):
                        raise
                equipment[identifier if identifier is not None else (None, index)] = merged
            values["equipment"] = list(equipment.values())
        for name, kind in (("airflow", AirflowSpec), ("delivery", DeliverySpec),
                           ("renewables", RenewablesSpec)):
            supplied = values.get(name, {})
            if name == "delivery":
                heating = supplied.get("heating")
                if isinstance(heating, dict) and heating.get("carrier") == "heat_pump" \
                        and heating.get("heat_pump_cop") is None:
                    requirements.append("delivery.heating.heat_pump_cop")
            try:
                kind.model_validate(supplied)
            except ValidationError as error:
                for item in error.errors():
                    if item["type"] == "missing" and isinstance(item["loc"][-1], str):
                        requirements.append(name + "." + ".".join(map(str, item["loc"])))
                    elif (name == "delivery" and item["type"] == "value_error"
                          and item["loc"] == ("heating",)
                          and "delivery.heating.heat_pump_cop" in requirements
                          and "requires an explicit COP" in item["msg"]):
                        continue
                    else:
                        raise
            if name == "airflow":
                _validate_airflow_properties(supplied)
            if name == "delivery":
                _validate_delivery_properties(supplied)
        _validate_hvac_properties(values)
        hvac = None if requirements else cls(**values)
        if hvac is not None:
            _validate_operation_hvac(None, hvac.airflow, hvac.delivery)
        return HVACTemplateResolution(template.template_id, _json(values), hvac,
            tuple(dict.fromkeys(requirements)), template.source_references, template.notes)


@dataclass(frozen=True)
class BuildingElement:
    """One installed area and construction, independent of computational faces.

    ``boundary`` is Outdoors, Ground, Adiabatic or Internal. An adiabatic or
    internal wall retains its construction and material quantities; it has no
    outdoor exposure. Legacy omitted values are inferred from the physical role.
    A physical window must be outdoors.
    """

    identifier: str
    role: ElementRole
    area_m2: float
    construction: Element | WindowElement | None = None
    part_id: str = "main"
    facade_id: str | None = None
    storey: int | None = None
    elevation_m: float | None = None
    component_ids: tuple[str, ...] = ()
    boundary: str | None = None

    def __post_init__(self):
        if not self.identifier or not math.isfinite(self.area_m2) or self.area_m2 < 0:
            raise ValueError("Physical element requires an ID and finite nonnegative area")
        object.__setattr__(self, "role", ElementRole(self.role))
        boundary = self.boundary
        if boundary is None:
            boundary = ("Ground" if self.role in {ElementRole.GROUND_FLOOR, ElementRole.BASEMENT_FLOOR,
                                                ElementRole.BASEMENT_WALL} else
                        "Internal" if self.role == ElementRole.INTERMEDIATE_FLOOR or self.role.is_int_wall
                        else "Outdoors")
        if boundary not in {"Outdoors", "Ground", "Adiabatic", "Internal"}:
            raise ValueError("Unsupported physical element boundary")
        if self.role == ElementRole.WINDOW and boundary != "Outdoors":
            raise ValueError("Physical windows require an Outdoors boundary")
        object.__setattr__(self, "boundary", boundary)
        if self.construction is not None:
            if not isinstance(self.construction, (Element, WindowElement)):
                raise TypeError("construction must be an EPSM Data Element or WindowElement")
            if self.construction.application != self.role:
                raise ValueError("Physical element role must match its construction")
        count = (1 if isinstance(self.construction, WindowElement) else
                 len(self.construction.components) if self.construction else 0)
        ids = tuple(self.component_ids) or tuple(str(uuid4()) for _ in range(count))
        if len(ids) != count or len(set(ids)) != len(ids):
            raise ValueError("Each installed component requires a unique occurrence ID")
        object.__setattr__(self, "component_ids", ids)

    @property
    def id(self):
        return self.identifier

    def with_changes(self, **changes):
        if "construction" in changes and "component_ids" not in changes:
            changes["component_ids"] = ()
        return replace(self, **changes)

    def __repr__(self):
        return bounded_summary(type(self).__name__, identifier=self.identifier,
                               role=self.role.value, area_m2=self.area_m2,
                               components=len(self.component_ids))

    __str__ = __repr__

    def to_dict(self):
        return self._record(_encode_element(self.construction))

    def _record(self, construction):
        """to_dict() with the construction already encoded."""
        return {"identifier": self.identifier, "role": self.role.value,
                "area_m2": self.area_m2, "construction": construction,
                "part_id": self.part_id, "facade_id": self.facade_id,
                "storey": self.storey, "elevation_m": self.elevation_m,
                "component_ids": list(self.component_ids), "boundary": self.boundary}

    @classmethod
    def from_dict(cls, data):
        values = dict(data)
        values["construction"] = _decode_element(values.get("construction"))
        return cls(**values)


def _element_records(elements):
    """to_dict() of every element, encoding each distinct construction once.

    A building has many elements and few constructions, and encoding a layered
    construction dominates to_dict(). Records of equal constructions share one
    encoded mapping, so the result is for serialising or decoding, not editing.
    """
    encoded = {}
    records = []
    for element in elements:
        construction = element.construction
        if construction not in encoded:
            encoded[construction] = _encode_element(construction)
        records.append(element._record(encoded[construction]))
    return records


def _copied_elements(elements):
    """Detached copies, as BuildingElement.from_dict(element.to_dict()) gives one by one."""
    decoded = {}
    copies = []
    for record in _element_records(elements):
        construction = record["construction"]
        if id(construction) not in decoded:
            decoded[id(construction)] = _decode_element(construction)
        copies.append(BuildingElement(**{**record, "construction": decoded[id(construction)]}))
    return tuple(copies)


def _restored_elements(records):
    """BuildingElement.from_dict for each record, decoding equal constructions once.

    Decoded constructions are immutable, so elements restored from one snapshot
    may share them, as ``_copied_elements`` does.
    """
    decoded = {}
    elements = []
    for record in records:
        construction = record.get("construction")
        key = _json(construction)
        if key not in decoded:
            decoded[key] = _decode_element(construction)
        elements.append(BuildingElement(**{**record, "construction": decoded[key]}))
    return elements


def _validated_installations(values):
    values = tuple(values)
    if any(not isinstance(value, Installation) for value in values):
        raise TypeError("installations must contain Installation records")
    if len({value.occurrence_id for value in values}) != len(values):
        raise ValueError("Installation occurrences must be unique")
    return values


def _validated_elements(values):
    """Check the physical collection; its receiving operation owns any copying."""
    values = tuple(values)
    if any(not isinstance(value, BuildingElement) for value in values):
        raise TypeError("elements must contain physical BuildingElement objects")
    if len({value.identifier for value in values}) != len(values):
        raise ValueError("Physical element identifiers must be unique")
    return values


@dataclass(frozen=True)
class Readiness:
    missing: tuple[str, ...] = ()
    unsupported: tuple[str, ...] = ()

    @property
    def ready(self):
        return not self.missing and not self.unsupported

    def __bool__(self):
        return self.ready

    def require(self):
        if not self:
            raise ValueError("Building is not ready: " + "; ".join((*self.missing, *self.unsupported)))
        return self

    def to_dict(self):
        return {"ready": self.ready, "missing": list(self.missing),
                "unsupported": list(self.unsupported)}

    def __repr__(self):
        summary = bounded_summary(type(self).__name__, ready=self.ready,
                                  missing=len(self.missing), unsupported=len(self.unsupported))
        if self.ready:
            return f"{summary}; next: run(weather=...)"
        first = (self.missing or self.unsupported)[0]
        first = first if len(first) <= 60 else first[:59] + "…"
        return f"{summary}; first to fix: {first}"

    __str__ = __repr__


_SNAPSHOT_SCHEMAS = frozenset(f"epsm.building/{n}" for n in range(1, 11))


def _check_snapshot_schema(data):
    if data.get("schema") not in _SNAPSHOT_SCHEMAS:
        raise ValueError("Unsupported Building snapshot schema")


@lru_cache(maxsize=128)
def _snapshot_quantities(text):
    # A snapshot is immutable and the inventory is a tuple of frozen rows, so
    # LCA and cost code that asks the same state several times shares one result
    # instead of rebuilding the Building each time.
    return BuildingSnapshot(text).to_building().quantities()


@dataclass(frozen=True)
class BuildingSnapshot:
    """Deep immutable resolved physical state, stored as canonical JSON."""

    _json: str

    @classmethod
    def from_dict(cls, data):
        _check_snapshot_schema(data)
        return cls(_json(data))

    @property
    def sha256(self):
        return hashlib.sha256(self._json.encode()).hexdigest()

    @property
    def id(self):
        return self.sha256

    def to_dict(self):
        return json.loads(self._json)

    def to_building(self, building_type=None):
        if building_type is None or building_type is Building:
            # This snapshot is already the origin: skip encoding the data again.
            data = self.to_dict()
            _check_snapshot_schema(data)
            return Building._from_dict(data, self)
        return building_type.from_dict(self.to_dict())

    @logged_operation("building.spec.convert", level=10)
    def to_spec(self, weather, *, geometry_cache=None):
        """Convert retained inputs, optionally reusing caller-owned geometry."""
        return self.to_building().to_spec(weather, geometry_cache=geometry_cache)

    def resolve(self, weather, *, geometry_cache=None):
        """Resolve retained physical inputs without initializing an engine."""
        from .resolved import resolve_snapshot

        return resolve_snapshot(self, weather, geometry_cache=geometry_cache)

    def quantities(self):
        """Material inventory of this state; equal snapshots share one result."""
        return _snapshot_quantities(self._json)

    def __repr__(self):
        return bounded_summary(type(self).__name__, format="epsm.building",
                               characters=len(self._json))

    __str__ = __repr__


@dataclass(frozen=True)
class RenovationStage:
    """One ordered renovation step and the building states before and after it.

    Attributes
    ----------
    stage_id : str
        Stable identity of the step.
    order : int
        Position of the step, counted from 1.
    before, after : BuildingSnapshot
        Physical states on either side of the step.
    measure_ids : tuple of str
        Measures applied in this step, in order.
    material_flows : MaterialFlows
        Installed, removed and retained material for this step.
    incompatible_measure_ids : tuple of str
        Measures that may not be selected in a later step.
    quantities : tuple of MeasureQuantities
        Resolved catalogue quantities for each measure.
    installed_by : tuple of (str, str)
        Pairs of installed occurrence ID and the measure that installed it.
    year : int or None
        Calendar year in which the step takes place, or None for an undated
        step. A dated building state is the ``after`` snapshot from this year on.
    """

    stage_id: str
    order: int
    before: BuildingSnapshot
    after: BuildingSnapshot
    measure_ids: tuple[str, ...]
    material_flows: MaterialFlows
    incompatible_measure_ids: tuple[str, ...] = ()
    quantities: tuple[MeasureQuantities, ...] = ()
    installed_by: tuple[tuple[str, str], ...] = ()
    year: int | None = None

    def __repr__(self):
        return bounded_summary(type(self).__name__, stage_id=self.stage_id,
                               order=self.order, year=self.year,
                               measures=len(self.measure_ids))

    def installing_measure(self, occurrence_id):
        """Measure ID that installed an occurrence in this stage, or None if unknown."""
        return dict(self.installed_by).get(occurrence_id)

    __str__ = __repr__


@dataclass(frozen=True)
class AuthoringLink:
    """An authoring revision following a renovation, without an assumed intervention.

    Both snapshots are retained. Changing installed identities or quantities
    requires a physical-history decision before lifecycle assessment is complete;
    changing an operating schedule does not invent material flows.
    """

    after_stage: int
    before: BuildingSnapshot
    after: BuildingSnapshot

    @property
    def changes_material_inventory(self):
        """Whether this revision changed installed physical quantities or identities."""
        fields = ("occurrence_id", "material_id", "element_id", "component_id", "layer_id",
                  "area_m2", "volume_m3", "mass_kg", "count", "kind")
        try:
            def inventory(snapshot):
                return sorted(tuple(getattr(row, field) for field in fields)
                              for row in snapshot.quantities())

            return inventory(self.before) != inventory(self.after)
        except (ValueError, TypeError):
            # An incomplete authoring state cannot establish unchanged inventory.
            return True

    def to_dict(self):
        return {"after_stage": self.after_stage,
                "before": self.before.to_dict(), "after": self.after.to_dict()}

    def __repr__(self):
        return bounded_summary(type(self).__name__, after_stage=self.after_stage)

    __str__ = __repr__


def _stage_year(year, previous):
    """Validate a renovation step's calendar year against the earlier steps."""
    if year is not None and (isinstance(year, bool) or not isinstance(year, int)):
        raise ValueError("A renovation year must be a whole calendar year, such as 2027")
    if previous and (year is None) != (previous[-1].year is None):
        raise ValueError("Either every renovation step has a year or none has one")
    if year is not None and previous and year < previous[-1].year:
        raise ValueError(f"Renovation year {year} is before the previous step "
                         f"({previous[-1].year}); steps must be in calendar order")
    return year


def _material_history_requirements(links):
    return tuple(
        f"material history after renovation step {link.after_stage}: authoring changed "
        "installed quantities or identities; resolve as an explicit renovation or revise the baseline"
        for link in links if link.changes_material_inventory)


class Building:
    """Editable physical building, with complete validation at method boundaries.

    The explicitly selected reference preset is illustrative, not calibrated evidence.
    Geometry/construction/HVAC/operation assignments are validated independently.
    ``readiness()`` describes what remains before a thermal simulation.
    ``zone_uses`` retains explicit zone/kind operation overrides, including a
    separately controlled conditioned basement. ``unconditioned_exchange``
    retains sourced attic/basement outdoor-air scenarios; an empty tuple does
    not infer ventilation. Both fields are detached on assignment and retained
    in schema-8 snapshots, independent of physical element ownership.
    ``construction_year`` is the optional calendar year the building was built,
    such as 1965. It does not change any simulation; assessments use it for the
    age of existing components. It is kept in schema-10 snapshots.
    """

    def __init__(self, *, preset=None, identifier="building",
                 geometry=None, construction_set=None, facade=None, hvac=None,
                 operation=None, zone_uses=(), unconditioned_exchange=(),
                 context=None, provenance=None, foundation=None,
                 ground_temperature=None, thermal_bridge_uplift_fraction=None,
                 thermal_bridge_delta_u_w_m2k=None, load_reference_area_m2=None,
                 load_reference_area_policy: Literal["conditioned_floor_area"] | None = None,
                 construction_year=None):
        if load_reference_area_m2 is not None and load_reference_area_policy is not None:
            raise ValueError("Choose either load_reference_area_m2 or load_reference_area_policy")
        self._elements = ()
        self._installations = ()
        self._stages = ()
        self._authoring_links = ()
        self._material_flows = ()
        self._parent_snapshot_id = None
        self.preset = preset
        self.preset_revision = "5" if preset is not None else None
        supplied = {name for name, value in (("geometry", geometry),
            ("construction_set", construction_set), ("facade", facade),
            ("hvac", hvac), ("operation", operation), ("foundation", foundation),
            ("ground_temperature", ground_temperature),
            ("thermal_bridge_uplift_fraction", thermal_bridge_uplift_fraction),
            ("thermal_bridge_delta_u_w_m2k", thermal_bridge_delta_u_w_m2k),
            ("load_reference_area_m2", load_reference_area_m2),
            ("load_reference_area_policy", load_reference_area_policy))
            if value is not None}
        self.identifier = identifier
        if preset is not None:
            if preset != "illustrative-reference":
                raise ValueError(f"Unknown Building preset {preset!r}")
            from epsm_data.catalogue import reference_construction_set, reference_hvac_template
            from epsm_data.profiles import select_operating_profile

            from .profile_resolution import resolve_operating_profile

            geometry = geometry if geometry is not None else GeometrySpec.from_footprint(
                Footprint.rectangle(20, 12), storeys=3, storey_height_m=2.8)
            construction_set = construction_set if construction_set is not None else reference_construction_set()
            hvac = hvac if hvac is not None else HVACSystem.from_template(reference_hvac_template())
            if operation is None:
                operation = OperationProfile.model_validate({
                    **resolve_operating_profile(select_operating_profile("multi_family")).operation.model_dump(),
                    "gain_partitions": GainPartitionSpec(policy="epsm_legacy_v1"),
                })
            foundation = foundation if foundation is not None else FoundationSpec(
                method="kiva",
                source="energyplus_24_2_kiva_unmeasured_defaults",
                soil_conductivity_w_mk=1.73,
                soil_density_kg_m3=1842.0,
                soil_specific_heat_j_kgk=419.0,
                exposed_perimeter_fraction=1.0,
                wall_height_above_grade_m=0.0,
                wall_depth_below_slab_m=0.0,
                deep_ground_boundary="ZeroFlux",
                deep_ground_depth_m=40.0,
                far_field_width_m=40.0,
            )
            if thermal_bridge_uplift_fraction is None:
                thermal_bridge_uplift_fraction = 0.0
            if load_reference_area_m2 is None and load_reference_area_policy is None:
                load_reference_area_policy = "conditioned_floor_area"
            if facade is None:
                window = construction_set.elements.get(ElementRole.WINDOW)
                facade = FacadeSpec(default_wwr=.2, glazing=GlazingSpec(
                    u_value_w_m2k=window.u_value, solar_heat_gain_coefficient=window.shgc,
                    visible_transmittance=window.vt))
        self.geometry = geometry
        self.construction_set = construction_set
        self.facade = facade
        self.hvac = hvac
        self.operation = operation
        self.zone_uses = zone_uses
        self.unconditioned_exchange = unconditioned_exchange
        self.foundation = foundation
        self.ground_temperature = ground_temperature
        self.thermal_bridge_uplift_fraction = thermal_bridge_uplift_fraction
        self.thermal_bridge_delta_u_w_m2k = thermal_bridge_delta_u_w_m2k
        self.load_reference_area_m2 = load_reference_area_m2
        self.load_reference_area_policy = load_reference_area_policy
        self.construction_year = construction_year
        self.context = context if context is not None else ContextSpec()
        records = list(ProvenanceSpec.model_validate(provenance or {}).records)
        if preset is not None:
            paths = {r.field_path for r in records}
            records.extend(SourceRecord(field_path=name, status="assumed",
                source="illustrative-reference@5", assumption_profile="illustrative-reference@5")
                for name in ("geometry", "construction_set", "facade", "hvac", "operation",
                             "foundation", "thermal_bridge_uplift_fraction",
                             "load_reference_area_policy")
                if name not in supplied and name not in paths and getattr(self, name) is not None)
        self.provenance = ProvenanceSpec(records=tuple(records))

    def __setattr__(self, name, value):
        if name in {"preset", "preset_revision"} and hasattr(self, name):
            raise AttributeError("Preset identity is retained metadata; create a new Building to select a preset")
        kinds = {"geometry": GeometrySpec, "facade": FacadeSpec,
                 "operation": OperationProfile, "context": ContextSpec, "provenance": ProvenanceSpec}
        kinds.update({"foundation": FoundationSpec, "ground_temperature": GroundTemperatureSpec})
        if name in kinds and value is not None:
            kind = kinds[name]
            if name == "operation" and isinstance(value, UseSpec):
                value = value.model_dump()
            value = kind.model_validate(
                value.model_dump(exclude_unset=True) if isinstance(value, kind) else value)
        elif name in {"zone_uses", "unconditioned_exchange"}:
            kind = ZoneUseSpec if name == "zone_uses" else UnconditionedExchangeSpec
            value = tuple(kind.model_validate(item.model_dump() if isinstance(item, kind) else item)
                          for item in value)
            selectors = [(item.zone_name, item.zone_kind) if name == "zone_uses" else item.zone_kind
                         for item in value]
            if len(set(selectors)) != len(selectors):
                raise ValueError(f"Duplicate {name} selectors")
        elif name == "construction_set" and value is not None:
            if not isinstance(value, ConstructionSet):
                raise TypeError("construction_set must be an EPSM Data ConstructionSet")
            if not getattr(self, "_restoring_snapshot", False):
                # A snapshot restore passes a set it has just decoded and owns.
                value = _copy_construction(value)
        elif name == "hvac" and value is not None:
            if not isinstance(value, HVACSystem):
                raise TypeError("hvac must be an HVACSystem")
            if not getattr(self, "_restoring_snapshot", False):
                value = HVACSystem(**value.to_dict())
        elif name == "identifier" and (not isinstance(value, str) or not value.strip()):
            raise ValueError("identifier must be a nonempty string")
        elif name in ("thermal_bridge_uplift_fraction", "thermal_bridge_delta_u_w_m2k") and value is not None:
            value = TypeAdapter(Nonnegative).validate_python(value)
            if not math.isfinite(value):
                raise ValueError(f"{name} must be finite")
        elif name == "load_reference_area_m2" and value is not None:
            value = TypeAdapter(Positive).validate_python(value)
            if not math.isfinite(value):
                raise ValueError("load_reference_area_m2 must be finite")
            current_policy = getattr(self, "load_reference_area_policy", None)
            if current_policy is not None:
                assumed_profile = f"{getattr(self, 'preset', None)}@{getattr(self, 'preset_revision', None)}"
                policy_record = next((r for r in getattr(
                    self, "provenance", ProvenanceSpec()).records
                    if r.field_path == "load_reference_area_policy"), None)
                if not (policy_record and policy_record.status == "assumed"
                        and policy_record.assumption_profile == assumed_profile):
                    raise ValueError("Clear the policy before setting an explicit load-reference area")
                object.__setattr__(self, "load_reference_area_policy", None)
                if hasattr(self, "provenance"):
                    object.__setattr__(self, "provenance", ProvenanceSpec(records=tuple(
                        r for r in self.provenance.records
                        if r.field_path != "load_reference_area_policy")))
        elif name == "construction_year" and value is not None:
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError("construction_year must be a whole calendar year, such as 1965")
        elif name == "load_reference_area_policy" and value is not None:
            value = TypeAdapter(Literal["conditioned_floor_area"]).validate_python(value)
            if getattr(self, "load_reference_area_m2", None) is not None:
                raise ValueError("Clear the area before setting a load-reference area policy")
        object.__setattr__(self, name, value)
        if name in {"geometry", "construction_set", "facade", "hvac", "operation",
                    "zone_uses", "unconditioned_exchange", "foundation", "ground_temperature", "thermal_bridge_uplift_fraction",
                    "thermal_bridge_delta_u_w_m2k", "load_reference_area_m2", "load_reference_area_policy"} \
                and hasattr(self, "provenance"):
            object.__setattr__(self, "provenance", ProvenanceSpec(records=tuple(
                r for r in self.provenance.records
                if r.field_path != name and not r.field_path.startswith(name + "."))))
        if name in {"geometry", "construction_set", "facade"} and not getattr(self, "_restoring_snapshot", False):
            self._rebuild_elements(reassign=name == "construction_set")

    def __delattr__(self, name):
        if name in {"preset", "preset_revision"}:
            raise AttributeError("Preset identity cannot be deleted")
        object.__delattr__(self, name)

    @property
    def id(self):
        return self.identifier

    def __repr__(self):
        return bounded_summary(type(self).__name__, identifier=self.identifier,
                               parts=len(self.geometry.parts) if self.geometry else 0,
                               elements=len(self.elements), stages=len(self.stages),
                               preset=self.preset) + "; try building.check()"

    __str__ = __repr__

    @classmethod
    def empty(cls, **kwargs):
        return cls(preset=None, **kwargs)

    @classmethod
    def from_footprint(cls, footprint, *, storeys=None, storey_height_m=None,
                       storey_elevations_m=None, identifier="building", construction_set=None,
                       facade=None, hvac=None, operation=None, zone_uses=(),
                       unconditioned_exchange=(), context=None, foundation=None,
                       ground_temperature=None, thermal_bridge_uplift_fraction=None,
                       thermal_bridge_delta_u_w_m2k=None,
                       load_reference_area_m2=None, load_reference_area_policy=None,
                       **geometry_options):
        geometry = GeometrySpec.from_footprint(
            footprint, storeys=storeys, storey_height_m=storey_height_m,
            storey_elevations_m=storey_elevations_m, **geometry_options)
        return cls.empty(identifier=identifier, geometry=geometry,
                         construction_set=construction_set, facade=facade, hvac=hvac,
                         operation=operation, zone_uses=zone_uses,
                         unconditioned_exchange=unconditioned_exchange,
                         context=context, foundation=foundation,
                         ground_temperature=ground_temperature,
                         thermal_bridge_uplift_fraction=thermal_bridge_uplift_fraction,
                         thermal_bridge_delta_u_w_m2k=thermal_bridge_delta_u_w_m2k,
                         load_reference_area_m2=load_reference_area_m2,
                         load_reference_area_policy=load_reference_area_policy)

    @property
    def effective_load_reference_area_m2(self):
        """Return the explicit or policy-resolved load area, separate from physical floor area."""
        if self.load_reference_area_m2 is not None:
            return self.load_reference_area_m2
        if self.load_reference_area_policy == "conditioned_floor_area" and self.geometry is not None:
            return self.geometry.conditioned_floor_area_m2
        return None

    @property
    def load_reference_area_basis(self):
        """Report whether the load area is explicit, policy-derived or still missing."""
        if self.load_reference_area_m2 is not None:
            return "explicit"
        if self.load_reference_area_policy is not None:
            return "policy"
        return "missing"

    @property
    def elements(self):
        return self._elements

    @elements.setter
    def elements(self, values):
        self._elements = _copied_elements(_validated_elements(values))

    @property
    def installations(self):
        """Products installed outside the layered envelope, retained in snapshots."""
        return self._installations

    def assign_construction(self, construction, *, element_ids=None):
        """Assign a resolved construction independently to selected physical elements."""
        selected = set(element_ids or [e.identifier for e in self.elements
                                      if e.role == construction.application])
        if not selected or not selected <= {e.identifier for e in self.elements}:
            raise ValueError("Construction targets must identify existing physical elements")
        updated = tuple(e.with_changes(construction=construction) if e.identifier in selected else e
                        for e in self.elements)
        self.elements = updated
        return self

    def assign_element_u_value(self, target_u_w_m2k, *, component_name, layer_index,
                               element_ids, min_thickness_m=0.001, max_thickness_m=2.0):
        """Solve an explicit layer on selected physical elements, atomically.

        Updates this draft and returns ``self``. ``element_ids`` is a nonempty
        iterable of existing physical IDs. ``component_name`` and the zero-based
        ``layer_index`` identify a layer in each target's actual construction.
        Every target is solved and validated before any assignment is committed.
        A missing construction or infeasible target leaves the Building unchanged.

        The pure :func:`epsm_core.constructions.solve_element_insulation` defines target units,
        thickness bounds and the role films ``thermal_construction`` reports.
        Material identities/fractions, installed component IDs, geometry and
        unselected constructions stay unchanged; quantities follow the solved
        physical layer depths. Role defaults in ``construction_set`` stay intact.

        This offline operation authors a physical assumption. It does not create
        a renovation stage or material flows. After an existing renovation, the
        normal authoring-history requirement still applies to changed quantities.
        Earlier snapshots and results remain immutable.
        """
        from .constructions import solve_element_insulation

        if isinstance(element_ids, (str, bytes)) or element_ids is None:
            raise ValueError("element_ids must contain explicit existing physical element IDs")
        try:
            identifiers = tuple(element_ids)
        except TypeError as error:
            raise ValueError("element_ids must be an iterable of physical element IDs") from error
        if not identifiers or any(not isinstance(identifier, str) or not identifier
                                  for identifier in identifiers):
            raise ValueError("element_ids must contain explicit existing physical element IDs")
        selected = set(identifiers)
        if len(selected) != len(identifiers) or not selected <= {e.identifier for e in self.elements}:
            raise ValueError("element_ids must identify distinct existing physical elements")
        changes = {}
        for element in self.elements:
            if element.identifier not in selected:
                continue
            try:
                construction = solve_element_insulation(
                    element.construction, component_name, layer_index, target_u_w_m2k,
                    min_thickness_m=min_thickness_m, max_thickness_m=max_thickness_m)
            except ValueError as error:
                raise ValueError(f"Physical element {element.identifier!r}: {error}") from error
            changes[element.identifier] = element.with_changes(
                construction=construction, component_ids=element.component_ids)
        self.elements = tuple(changes.get(element.identifier, element) for element in self.elements)
        return self

    def assign_inputs(self, *, construction_set=None, operation=None, hvac=None,
                      facade_properties=None, airflow_properties=None, thermal_bridge_uplift_fraction=None,
                      thermal_bridge_delta_u_w_m2k=None, provenance=None, mode="replace"):
        """Validate and commit resolved inputs together, updating this Building.

        Parameters
        ----------
        construction_set : epsm_data.ConstructionSet, optional
            Replace supplied roles only. ``fill_missing`` assigns only physical
            elements that currently have no construction, retaining overrides.
        operation : OperationProfile or mapping, optional
            Validated occupancy, gains and schedules; no calendar is inferred.
        hvac : HVACSystem, optional
            Already resolved systems, including infiltration reference basis.
        airflow_properties : mapping, optional
            Validated AirflowSpec fields except topology. ``replace`` patches only
            supplied fields on the effective retained/supplied HVAC, preserving
            delivery and equipment. No system means an unmatched patch.
            ``fill_missing`` retains all known typed-system values, including zero,
            even when that system is supplied in this same call.
        facade_properties : mapping, optional
            Only ``glazing`` and ``solar_shading_factor`` are accepted. An absent
            facade stays missing: this operation never guesses opening geometry.
            Explicit glazing overrides supplied window performance, with its own
            property sources; window identity and opening geometry are retained.
        thermal_bridge_uplift_fraction : float, optional
            Nonnegative finite uplift. Zero explicitly assigns no uplift.
        thermal_bridge_delta_u_w_m2k : float, optional
            TABULA's absolute surcharge on the whole envelope area, carried by the walls
            and thermal top. Assigning it sets the uplift fraction to zero, and assigning
            an uplift fraction clears it: a Building keeps one bridge representation.
        provenance : ProvenanceSpec or mapping, optional
            Source records for changed inputs. Existing records for retained
            fields survive; replacement drops stale records at changed paths.
        mode : {"replace", "fill_missing"}
            Replace supplied sections or fill absent sections, respectively.
            Omitted sections always stay unchanged.

        Returns
        -------
        InputAssignmentReport
            Physical assignment paths and supplied roles with no geometry target.

        Notes
        -----
        Every supplied value is validated before committing any change, including
        inputs retained in ``fill_missing`` mode. Geometry, actual opening areas,
        element IDs, context, ground configuration and earlier snapshots remain
        unchanged. Authoring changes do not add renovation stages or material
        flows; later material changes remain visible in authoring lineage.
        No catalogue, weather, file or service is loaded.
        Known operation/HVAC contradictions are checked against the effective
        retained and supplied inputs. Calendar and complete geometry validation
        remain simulation-preparation checks.
        """
        if mode not in {"replace", "fill_missing"}:
            raise ValueError("mode must be 'replace' or 'fill_missing'")
        candidate = Building.from_dict(self._snapshot_data())
        records = ProvenanceSpec.model_validate(provenance or {}).records
        supplied = {
            "operation": operation, "hvac": hvac,
            "thermal_bridge_uplift_fraction": thermal_bridge_uplift_fraction,
            "thermal_bridge_delta_u_w_m2k": thermal_bridge_delta_u_w_m2k,
        }
        # The detached candidate validates all inputs, even those later retained.
        for name, value in supplied.items():
            if value is not None:
                setattr(candidate, name, value)
        if construction_set is not None:
            candidate.construction_set = construction_set
        properties = dict(facade_properties) if facade_properties is not None else None
        if properties is not None:
            if set(properties) - {"glazing", "solar_shading_factor"}:
                raise ValueError("facade_properties accepts glazing and solar_shading_factor only")
            if "glazing" in properties:
                properties["glazing"] = GlazingSpec.model_validate(properties["glazing"])
            if "solar_shading_factor" in properties:
                properties["solar_shading_factor"] = TypeAdapter(Fraction).validate_python(
                    properties["solar_shading_factor"])
        airflow_patch = dict(airflow_properties) if airflow_properties is not None else None
        if airflow_patch is not None:
            if set(airflow_patch) - (set(AirflowSpec.model_fields) - {"topology"}):
                raise ValueError("airflow_properties accepts AirflowSpec fields except topology")
            try:
                AirflowSpec.model_validate(airflow_patch)
            except ValidationError as error:
                # An unmatched partial patch may lack topology/infiltration,
                # but every supplied field must obey model bounds/finiteness.
                if any(item["type"] != "missing" or not isinstance(item["loc"][-1], str)
                       for item in error.errors()):
                    raise
            _validate_airflow_properties(airflow_patch)
        applied, replaced, retained, unmatched, changed = [], [], [], [], set()
        updates = {}
        for name, value in supplied.items():
            if value is None:
                continue
            if mode == "fill_missing" and getattr(self, name) is not None:
                retained.append(name)
            else:
                (applied if getattr(self, name) is None else replaced).append(name)
                updates[name] = getattr(candidate, name)
                changed.add(name)
        # A Building keeps one thermal-bridge representation; the newly assigned one wins.
        bridges = ("thermal_bridge_uplift_fraction", "thermal_bridge_delta_u_w_m2k")
        if all(name in updates for name in bridges):
            raise ValueError("Supply only one thermal-bridge representation")
        for name, other in (bridges, bridges[::-1]):
            if name in updates and getattr(self, other) is not None:
                updates[other] = None
                changed.add(other)
        if properties is not None:
            if self.facade is None:
                unmatched.append("facade_properties")
            elif mode == "fill_missing":
                retained.append("facade_properties")
            else:
                updates["facade"] = self.facade.updated(**properties)
                replaced.append("facade_properties")
                changed.update("facade." + name for name in properties)
        construction_targets = set()
        if construction_set is not None:
            from .physical_geometry import construction_source_role, physical_construction

            incoming = candidate.construction_set
            existing = self.construction_set.elements if self.construction_set else {}
            generated = {element.identifier: element for element in candidate.elements}
            targets = []
            for element in self.elements:
                selected = generated.get(element.identifier, element)
                # The explicit BASEMENT_FLOOR role selects soil independently of
                # basement presence. Preserve an already installed assignment in
                # fill_missing mode; replace may adopt the incoming soil role.
                if (selected.role != element.role
                        and {selected.role, element.role} <= {ElementRole.GROUND_FLOOR, ElementRole.BASEMENT_FLOOR}
                        and (selected.role == ElementRole.BASEMENT_FLOOR
                             and ElementRole.BASEMENT_FLOOR in incoming.elements
                             or selected.role == ElementRole.GROUND_FLOOR
                             and ElementRole.GROUND_FLOOR in incoming.elements
                             and not self.geometry.basement_depth_m)
                        and not (mode == "fill_missing" and element.construction is not None)):
                    element = element.with_changes(role=selected.role, construction=None)
                source_role = construction_source_role(self.geometry, element, incoming.elements)
                targets.append((element, source_role))
            values = dict(existing)
            for role, construction in incoming.elements.items():
                if not any(source_role == role for _, source_role in targets):
                    unmatched.append("construction:" + role.value)
                elif mode == "replace" or role not in values:
                    values[role] = construction
                    changed.add("construction_set.elements." + role.value)
            for element, source_role in targets:
                if (source_role != element.role and source_role in incoming.elements
                        and (mode == "replace" or element.construction is None)
                        and element.role in values):
                    # Do not retain an older TOP_FLOOR that would take priority
                    # over the newly assigned compact ROOF on regeneration.
                    del values[element.role]
                    changed.add("construction_set.elements." + element.role.value)
            if (not self.geometry.basement_depth_m
                    and ElementRole.GROUND_FLOOR in incoming.elements
                    and ElementRole.BASEMENT_FLOOR not in incoming.elements
                    and any(element.role == ElementRole.GROUND_FLOOR
                            and element.identifier.endswith(".ground_floor")
                            and (mode == "replace" or element.construction is None)
                            for element, _ in targets)
                    and ElementRole.BASEMENT_FLOOR in values):
                # An explicit at-grade GROUND_FLOOR replacement also replaces
                # the old soil-role default, so regeneration keeps this choice.
                del values[ElementRole.BASEMENT_FLOOR]
                changed.add("construction_set.elements." + ElementRole.BASEMENT_FLOOR.value)
            if values != dict(existing):
                # A mixed default set is a new authored composition, not the
                # incoming catalogue snapshot with another snapshot's identity.
                updates["construction_set"] = ConstructionSet(elements=values)
            elements = []
            for element, source_role in targets:
                path = "construction:" + element.identifier
                if source_role not in incoming.elements:
                    retained.append(path)
                    elements.append(element)
                elif mode == "fill_missing" and element.construction is not None:
                    retained.append(path)
                    elements.append(element)
                else:
                    (applied if element.construction is None else replaced).append(path)
                    elements.append(element.with_changes(
                        construction=physical_construction(self.geometry, element, incoming.elements)))
                    path = "elements." + element.identifier + ".construction"
                    changed.add(path)
                    construction_targets.add(path)
            # Copy through the public element validation without regenerating openings.
            candidate.elements = elements
            updates["_elements"] = candidate.elements
        glazing_targets = set()
        if properties is not None and self.facade is not None and mode == "replace" \
                and "glazing" in properties:
            glazing = properties["glazing"]
            elements = []
            for element in updates.get("_elements", self.elements):
                if element.role != ElementRole.WINDOW:
                    elements.append(element)
                    continue
                if not isinstance(element.construction, WindowElement):
                    unmatched.append("construction:" + element.identifier)
                    elements.append(element)
                    continue
                window = element.construction.with_changes(
                    u_value=glazing.u_value_w_m2k, shgc=glazing.solar_heat_gain_coefficient,
                    vt=glazing.visible_transmittance)
                elements.append(element.with_changes(construction=window))
                path = "elements." + element.identifier + ".construction"
                if path not in construction_targets:
                    changed.update(path + "." + name for name in ("u_value", "shgc", "vt"))
                glazing_targets.add(path)
            candidate.elements = elements
            updates["_elements"] = candidate.elements

        effective_hvac = updates.get("hvac", self.hvac)
        airflow_changed = set()
        if airflow_patch is not None:
            if effective_hvac is None:
                unmatched.append("airflow_properties")
            elif mode == "fill_missing":
                retained.extend("hvac.airflow." + name for name in airflow_patch)
            else:
                effective_hvac = effective_hvac.with_changes(
                    airflow=effective_hvac.airflow.updated(**airflow_patch))
                updates["hvac"] = effective_hvac
                airflow_changed = {"hvac.airflow." + name for name in airflow_patch}
                changed.update(airflow_changed)
                replaced.extend("hvac.airflow." + name for name in airflow_patch)
        if effective_hvac is not None:
            _validate_operation_hvac(updates.get("operation", self.operation),
                                     effective_hvac.airflow, effective_hvac.delivery)

        def affected(path):
            return any(path == key or path.startswith(key + ".") for key in changed)

        def split_source(record, value, excluded):
            # Broad provenance is narrowed before partial edits, so unchanged
            # roles and facade geometry keep their original sources.
            path = record.field_path
            if any(path == key or path.startswith(key + ".") for key in excluded):
                return []
            if not any(key.startswith(path + ".") for key in excluded) or not isinstance(value, dict):
                return [record]
            return [child for key, item in value.items()
                    for child in split_source(record.updated(field_path=path + "." + key), item, excluded)]

        state = self._snapshot_data()
        state["elements"] = {element.identifier: {
            **element.to_dict(),
            "construction": element.construction.to_dict() if element.construction else None,
        } for element in self.elements}

        def source_value(path):
            value = state
            while path:
                if not isinstance(value, dict):
                    return None
                # Physical IDs contain dots. Match the complete loaded key
                # before interpreting dots as paths within its construction.
                keys = [key for key in value if path == key or path.startswith(key + ".")]
                if not keys:
                    return None
                key = max(keys, key=len)
                value, path = value[key], path[len(key):].lstrip(".")
            return value

        previous = [child for record in self.provenance.records
                    for child in split_source(record, source_value(record.field_path), changed)]
        for record in records:
            paths = ([record.field_path] if affected(record.field_path) else
                     [key for key in changed if key.startswith(record.field_path + ".")])
            # A construction-set source also describes its actual element assignments.
            if record.field_path == "construction_set" and construction_set is not None:
                paths.extend(key for key in changed if key.startswith("elements.")
                             and not any(key == path or key.startswith(path + ".")
                                         for path in glazing_targets))
                paths.extend(path + "." + name for path in glazing_targets & construction_targets
                             for name in ("name", "archetype", "application", "boverket_id"))
            glazing_fields = {"u_value_w_m2k": "u_value",
                              "solar_heat_gain_coefficient": "shgc",
                              "visible_transmittance": "vt"}
            for name, physical_name in glazing_fields.items():
                if record.field_path in {"facade", "facade.glazing", "facade.glazing." + name}:
                    paths.extend(path + "." + physical_name for path in glazing_targets)
            for path in sorted(set(paths)):
                item = record.updated(field_path=path)
                if hvac is not None and airflow_changed and path in {"hvac", "hvac.airflow"}:
                    values = effective_hvac.to_dict() if path == "hvac" else effective_hvac.airflow.model_dump(mode="json")
                    previous.extend(split_source(item, values, airflow_changed))
                else:
                    previous.append(item)
        updates["provenance"] = ProvenanceSpec(records=tuple(previous))
        # Every value is detached and validated above; committing cannot invoke a
        # setter that rebuilds geometry or removes freshly attached source records.
        for name, value in updates.items():
            object.__setattr__(self, name, value)
        report = InputAssignmentReport(tuple(applied), tuple(replaced),
                                       tuple(retained), tuple(unmatched))
        logger.info("Assigned resolved building inputs: %d applied, %d replaced, %d retained, "
                    "%d unmatched", len(applied), len(replaced), len(retained), len(unmatched),
                    extra={"epsm_event": "building.inputs.assigned",
                           "epsm_context": {"building_id": self.identifier},
                           "epsm_details": {"applied": len(applied), "replaced": len(replaced),
                                            "retained": len(retained), "unmatched": len(unmatched)}})
        return report

    def _rebuild_elements(self, *, reassign=False):
        geometry = getattr(self, "geometry", None)
        if geometry is None:
            self._elements = ()
            return
        previous = {e.identifier: e for e in self._elements}
        from .physical_geometry import physical_elements

        generated = physical_elements(geometry, getattr(self, "facade", None),
                                      getattr(self, "construction_set", None))
        # An element keeps its own construction while its role stays the same. A
        # geometry change can give it another role, such as the floor over a
        # basement that becomes heated; it then takes that role's construction.
        self._elements = tuple(
            replace(e, construction=previous[e.identifier].construction,
                    component_ids=previous[e.identifier].component_ids)
            if (not reassign and e.identifier in previous
                and previous[e.identifier].construction
                and previous[e.identifier].role == e.role)
            else e for e in generated)

    def check(self, engine=None, *, weather=None):
        """Say whether this building is ready to simulate, and what is missing.

        Parameters
        ----------
        engine : str, optional
            ``"energyplus"``, ``"rc"`` or ``"epsm_rc"``, or None for the inputs
            every engine needs. With an installed engine, its own check is used.
        weather : Weather or path-like, optional
            Weather to check alongside the building.

        Returns
        -------
        Readiness
            Missing inputs and unsupported features; true when ready.

        Examples
        --------
        >>> from epsm_core import Building
        >>> Building(preset="illustrative-reference").check().ready
        True
        >>> Building.empty().check().missing[0]
        'geometry'
        """
        if engine is None:
            return self.readiness()
        from .engines import engine as create

        return create(engine).check(self, weather=weather)

    def run(self, *, weather, engine="rc", directory=None, **options):
        """Simulate one year of this building with an engine.

        Parameters
        ----------
        weather : Weather or path-like
            Complete annual EPW.
        engine : str
            ``"rc"`` (default, needs epsm_rc installed), ``"energyplus"`` (needs
            EnergyPlus 24.2) or another installed engine. RC runs with its
            registered default settings unless ``settings=`` is given.
        directory : path-like, optional
            Where the engine writes its files.
        **options
            Engine options, such as ``energyplus=`` or RC ``settings=``.

        Returns
        -------
        SimulationResult
            Hourly and annual results in the shared Core format.

        Raises
        ------
        ValueError
            The building is not ready for the engine; ``check(engine)`` says why.
            Also raised when the engine is not installed, for example the
            default ``"rc"`` without epsm_rc; the message names the choices.
        """
        from .engines import engine as create

        return create(engine, **options).run(self, weather=weather, directory=directory)

    def readiness(self, purpose="energy", *, engine=None, rc_context_shading=None,
                  rc_overhang_shading=None, rc_facade_detail_shading=None):
        """Check physical inputs and the caller's declared RC shading capabilities.

        RC adapters implementing context shading can declare that support with
        ``rc_context_shading=True``. By default, an installed stable RC release
        >=0.8.3 declares that capability; missing, older or unrecognized releases
        retain the rejection that prevents silently ignored neighbours.

        Overhangs follow the same rule with ``rc_overhang_shading``: by default an
        installed stable RC release >=0.12.1 declares it. Reveals and balconies
        (including balcony screens used as side fins) follow it with
        ``rc_facade_detail_shading``, declared by default by a stable RC release
        >=0.13.0. All three apply only when ``engine="epsm_rc"``.
        """
        if engine == "rc":  # what researchers write; results store "epsm_rc"
            engine = "epsm_rc"
        if engine not in {None, "energyplus", "epsm_rc"}:
            raise ValueError(
                f"Unsupported simulation engine {engine!r}; use 'rc' or 'energyplus'")
        if purpose not in {"geometry", "energy", "quantities", "inventory", "lca"}:
            raise ValueError(f"Unknown readiness purpose {purpose!r}")
        missing, unsupported = [], []
        if self.geometry is None:
            missing.append("geometry")
        if purpose == "geometry":
            return Readiness(tuple(missing))
        from .physical_geometry import geometry_limitations

        if self.geometry is not None:
            unsupported.extend(geometry_limitations(self.geometry))
        if not self.elements:
            missing.append("physical elements")
        missing.extend(f"construction:{e.identifier}" for e in self.elements
                       if e.construction is None)
        if self.facade is None:
            missing.append("facade (explicit opening/opaque-area information)")
        if purpose not in {"quantities", "inventory", "lca"}:
            if self.geometry is not None and self.facade is not None:
                from .physical_geometry import physical_geometry_mismatches

                unsupported.extend(physical_geometry_mismatches(
                    self.geometry, self.facade, self.elements))
            for name in ("hvac", "operation"):
                if getattr(self, name) is None:
                    missing.append(name)
            missing.extend(self._ground_boundary_missing())
            if self.thermal_bridge_uplift_fraction is None and self.thermal_bridge_delta_u_w_m2k is None:
                missing.append("thermal_bridge_uplift_fraction")
            if self.load_reference_area_m2 is None and self.load_reference_area_policy is None:
                missing.append("load_reference_area_m2 or load_reference_area_policy")
            elif self.load_reference_area_m2 is not None and self.load_reference_area_policy is not None:
                unsupported.append("Choose either load_reference_area_m2 or load_reference_area_policy")
            if (engine == "energyplus" and self.foundation is not None
                    and self.foundation.footing_wall is not None
                    and len(self.foundation.footing_wall.layers) > 10):
                unsupported.append("foundation.footing_wall: EnergyPlus supports at most 10 layers")
            if engine == "epsm_rc" and self.geometry is not None:
                if any(not p.conditioned for p in self.geometry.parts):
                    unsupported.append("epsm_rc requires conditioned above-grade parts")
                if self.geometry.basement_depth_m and not self.geometry.basement_conditioned:
                    unsupported.append("epsm_rc cannot aggregate an unconditioned basement")
                if any(self.geometry.roof_for(p).topology == "conditioned_attic"
                       for p in self.geometry.parts):
                    unsupported.append("epsm_rc does not model conditioned attics yet")
                if self.context.buildings and rc_context_shading is None:
                    rc_context_shading = _installed_rc_at_least((0, 8, 3))
                if self.context.buildings and not rc_context_shading:
                    unsupported.append("epsm_rc does not model explicit context shading")
                facade = self.facade
                if facade is not None:
                    # RC models overhangs from 0.12.1, reveals and balconies from 0.13.0.
                    details = bool(facade.balconies or facade.reveal_depth_m
                                   or any(o.reveal_depth_m for o in facade.overrides))
                    overhangs = bool(facade.overhang.depth_m
                                     or any(o.overhang and o.overhang.depth_m
                                            for o in facade.overrides))
                    if overhangs and rc_overhang_shading is None:
                        rc_overhang_shading = _installed_rc_at_least((0, 12, 1))
                    if details and rc_facade_detail_shading is None:
                        rc_facade_detail_shading = _installed_rc_at_least((0, 13, 0))
                    if ((details and not rc_facade_detail_shading)
                            or (overhangs and not rc_overhang_shading)):
                        unsupported.append(
                            "epsm_rc does not model explicit facade shading geometry")
                    if facade.measured_windows:
                        unsupported.append("epsm_rc does not read measured windows yet")
            for element in self.elements:
                if (element.role == ElementRole.WINDOW and element.construction is not None
                        and not isinstance(element.construction, WindowElement)):
                    unsupported.append(
                        f"{element.identifier}: layered window thermal representation is unsupported")
                if not isinstance(element.construction, Element):
                    continue
                layers = [s.layer for c in element.construction.components for s in c.layers]
                if engine == "energyplus" and len(layers) > 10:
                    unsupported.append(f"{element.identifier}: EnergyPlus supports at most 10 layers")
                if any(abs(m.thickness - layer.thickness) > 1e-9
                       for layer in layers for m in layer.materials):
                    unsupported.append(f"{element.identifier}: unequal parallel thermal path depths")
        if engine == "energyplus" and not missing and not unsupported \
                and self.foundation is not None and self.foundation.method == "kiva":
            from .preflight import _preflight_building_kiva

            unsupported.extend(_preflight_building_kiva(self).unsupported)
        return Readiness(tuple(missing), tuple(unsupported))

    def _ground_boundary_missing(self):
        """Return missing ground inputs without resolving omitted authoring values."""
        missing = []
        foundation = self.foundation
        temperatures = self.ground_temperature
        if foundation is None:
            return ("foundation",)
        supplied = foundation.model_fields_set
        if "method" not in supplied:
            missing.append("foundation.method")
            return tuple(missing)
        if foundation.method == "kiva":
            if temperatures is not None:
                missing.append("Kiva conflicts with prescribed ground temperatures")
            required = (
                "source", "soil_conductivity_w_mk", "soil_density_kg_m3",
                "soil_specific_heat_j_kgk", "exposed_perimeter_fraction",
                "wall_height_above_grade_m", "wall_depth_below_slab_m",
                "deep_ground_boundary", "deep_ground_depth_m", "far_field_width_m",
            )
            missing.extend(f"foundation.{name}" for name in required if name not in supplied)
            if foundation.footing_material is not None:
                missing.extend(f"foundation.{name}" for name in ("footing_depth_m", "footing_width_m")
                               if name not in supplied)
        elif foundation.method == "prescribed_temperature":
            kiva_only = supplied - {"method", "source"}
            if kiva_only:
                missing.append("prescribed_temperature cannot include Kiva parameters")
            if temperatures is None:
                missing.append("ground_temperature")
            else:
                temperature_fields = temperatures.model_fields_set
                missing.extend(f"ground_temperature.{name}" for name in
                               ("monthly_temperatures_c", "source")
                               if name not in temperature_fields)
        return tuple(missing)

    def quantities(self):
        self.readiness("quantities").require()
        return material_inventory(self.elements, self.hvac.equipment if self.hvac else (),
                                  self.installations)

    def end_of_life_quantities(self, *, after_stage=None):
        """Return every material occurrence still in place, for end-of-life accounting.

        Parameters
        ----------
        after_stage : int, optional
            Order of a renovation stage: report what is in place right after it.
            Default: the building as it is now, after all its stages.

        Returns
        -------
        EndOfLifeInventory
            One row per installed occurrence (``InPlaceQuantity``) with its quantity
            and the stage and measure that installed it (None for the baseline).

        Raises
        ------
        ValueError
            ``after_stage`` names no stage, or the building is not complete enough for
            quantities (see ``readiness("quantities")``).

        Notes
        -----
        Material removed by a stage is not in place afterwards; it is in that stage's
        ``material_flows.removed``, so removals and this call together cover every
        occurrence exactly once. Core gives quantities only; end-of-life modules and
        factors (C1-C4) belong to the LCA. No files or services are read.

        Examples
        --------
        Example::

            from epsm_core import Building

            building = Building(preset="illustrative-reference")
            in_place = building.end_of_life_quantities()
            assert len(in_place) == len(building.quantities())
            assert set(in_place.by_stage()) == {None}
        """
        from .inventory import end_of_life_inventory

        if after_stage is None:
            return end_of_life_inventory(self.quantities(), self.stages)
        stage = next((s for s in self.stages if s.order == after_stage), None)
        if stage is None:
            raise ValueError(f"No renovation stage with order {after_stage!r}")
        earlier = [s for s in self.stages if s.order <= after_stage]
        return end_of_life_inventory(stage.after.quantities(), earlier)

    def _snapshot_data(self):
        data = {
            "schema": "epsm.building/8", "identifier": self.identifier, "preset": self.preset,
            "preset_revision": self.preset_revision,
            "provenance": self.provenance.model_dump(mode="json"),
            "geometry": self.geometry.model_dump(mode="json") if self.geometry else None,
            "construction_set": construction_set_to_dict(self.construction_set)
            if self.construction_set else None,
            "facade": self.facade.model_dump(mode="json") if self.facade else None,
            "hvac": self.hvac.to_dict() if self.hvac else None,
            "operation": self.operation.model_dump(mode="json") if self.operation else None,
            "zone_uses": [item.model_dump(mode="json") for item in self.zone_uses],
            "unconditioned_exchange": [item.model_dump(mode="json")
                                       for item in self.unconditioned_exchange],
            "foundation": self.foundation.model_dump(mode="json", exclude_unset=True)
            if self.foundation else None,
            "ground_temperature": self.ground_temperature.model_dump(mode="json", exclude_unset=True)
            if self.ground_temperature else None,
            "thermal_bridge_uplift_fraction": self.thermal_bridge_uplift_fraction,
            **({"thermal_bridge_delta_u_w_m2k": self.thermal_bridge_delta_u_w_m2k}
               if self.thermal_bridge_delta_u_w_m2k is not None else {}),
            "load_reference_area_m2": self.load_reference_area_m2,
            "load_reference_area_policy": self.load_reference_area_policy,
            "context": self.context.model_dump(mode="json"),
            "elements": _element_records(self.elements),
        }
        if self.installations:
            # Schema 9 only adds installations; schema-8 snapshots keep their hashes.
            data["schema"] = "epsm.building/9"
            data["installations"] = [item.to_dict() for item in self.installations]
        if self.construction_year is not None:
            # Schema 10 only adds the construction year; earlier snapshots keep their hashes.
            data["schema"] = "epsm.building/10"
            data["construction_year"] = self.construction_year
        return data

    def snapshot(self):
        """Capture state without rewriting an untouched historical snapshot."""
        text = _json(self._snapshot_data())  # always a current schema; serialised once
        if self._loaded_state() == text:
            return self._origin_snapshot
        return BuildingSnapshot(text)

    def _loaded_state(self):
        """Serialised state as restored from a snapshot, encoded on first use."""
        data = getattr(self, "_origin_data", None)
        if data is not None:
            object.__setattr__(self, "_origin_state", _json(data))
            object.__setattr__(self, "_origin_data", None)
        return getattr(self, "_origin_state", None)

    @classmethod
    def from_dict(cls, data):
        return cls._from_dict(data, BuildingSnapshot.from_dict(data))

    @classmethod
    def _from_dict(cls, data, origin):
        # ``origin`` is the snapshot of ``data``; from_dict also checks its schema.
        result = cls.empty(identifier=data["identifier"])
        # Stored elements own their historical physical identity. Loading the
        # validated fields must not invoke a newer thermal-geometry algorithm
        # before those elements are restored. Normal edits regenerate as usual.
        object.__setattr__(result, "_restoring_snapshot", True)
        result.geometry = data["geometry"]
        result.construction_set = construction_set_from_dict(data["construction_set"]) \
            if data.get("construction_set") else None
        result.facade = data["facade"]
        result.hvac = HVACSystem(**data["hvac"]) if data["hvac"] else None
        result.operation = data["operation"]
        result.zone_uses = data.get("zone_uses", ())
        result.unconditioned_exchange = data.get("unconditioned_exchange", ())
        result.foundation = data.get("foundation")
        result.ground_temperature = data.get("ground_temperature")
        result.thermal_bridge_uplift_fraction = data.get("thermal_bridge_uplift_fraction")
        result.thermal_bridge_delta_u_w_m2k = data.get("thermal_bridge_delta_u_w_m2k")
        result.load_reference_area_m2 = data.get("load_reference_area_m2")
        result.load_reference_area_policy = data.get("load_reference_area_policy")
        result.construction_year = data.get("construction_year")
        result.context = data.get("context", {})
        # These objects were just decoded and validated into this new Building.
        # The public setter's defensive serialize/copy pass would decode them
        # all again; only its collection-level uniqueness rule remains here.
        result._elements = _validated_elements(_restored_elements(data["elements"]))
        result._installations = _validated_installations(
            Installation(**item) for item in data.get("installations", ()))
        object.__setattr__(result, "_restoring_snapshot", False)
        object.__setattr__(result, "preset", data.get("preset"))
        object.__setattr__(result, "preset_revision", data.get("preset_revision"))
        result.provenance = data.get("provenance", {})
        result._origin_snapshot = origin
        # Capture the restored state now (fresh plain data the Building never
        # shares) but serialise it only if snapshot() needs the comparison.
        object.__setattr__(result, "_origin_data", result._snapshot_data())
        return result

    @classmethod
    def from_snapshot(cls, snapshot):
        return cls.from_dict(snapshot.to_dict())

    def to_dict(self):
        return self.snapshot().to_dict()

    def _copy_runtime_configuration_to(self, child):
        """Optional subclass hook for evaluation settings; never copy result history."""

    def copy(self):
        child = type(self).from_snapshot(self.snapshot())
        child._stages = self._stages
        child._authoring_links = self.authoring_links
        child._material_flows = self._material_flows
        child._parent_snapshot_id = self._parent_snapshot_id
        self._copy_runtime_configuration_to(child)
        return child

    @property
    def stages(self):
        return self._stages

    @property
    def material_flows(self):
        return self._material_flows

    @property
    def parent_snapshot_id(self):
        return self._parent_snapshot_id

    @property
    def authoring_links(self):
        """Preserved edits between stages, plus edits after the most recent stage.

        The current editable state is one authoring revision, not another
        renovation stage. Its material changes are never inferred as installations.
        """
        historical = tuple(link for link in self._authoring_links
                           if link.after_stage < len(self.stages))
        if self.stages:
            before, after = self.stages[-1].after, self.snapshot()
            if before.sha256 != after.sha256:
                return (*historical, AuthoringLink(len(self.stages), before, after))
        return historical

    @property
    def material_history_requirements(self):
        """Unresolved material-affecting authoring edits, including the current draft."""
        return _material_history_requirements(self.authoring_links)

    def lineage_to_dict(self):
        """Detached ordered history, separate from the physical snapshot."""
        links = self.authoring_links
        return {"parent_snapshot_id": self.parent_snapshot_id,
                "authoring_links": [link.to_dict() for link in links],
                "material_history_requirements": list(_material_history_requirements(links)),
                "stages": [
            {"stage_id": stage.stage_id, "order": stage.order,
             "before": stage.before.to_dict(), "after": stage.after.to_dict(),
             "measure_ids": list(stage.measure_ids),
             "incompatible_measure_ids": list(stage.incompatible_measure_ids),
             "quantities": [q.to_dict() for q in stage.quantities],
             "installed_by": dict(stage.installed_by),
             "year": stage.year}
            for stage in self.stages]}

    def restore_lineage(self, data):
        """Restore renovation and authoring links without inventing material flows.

        Every discontinuity between renovation snapshots or the current state
        requires a matching explicit authoring link. A failed restore is atomic.
        """
        from .inventory import MaterialInventory

        stages = []
        for order, item in enumerate(data.get("stages", ()), 1):
            if item["order"] != order or not item["stage_id"]:
                raise ValueError("Lineage stages require contiguous order and nonempty identities")
            year = _stage_year(item.get("year"), stages)
            before = BuildingSnapshot.from_dict(item["before"])
            after = BuildingSnapshot.from_dict(item["after"])
            old = {q.occurrence_id: q for q in before.quantities()}
            new = {q.occurrence_id: q for q in after.quantities()}
            flow = MaterialFlows(item["stage_id"], order,
                MaterialInventory(q for key, q in new.items() if key not in old),
                MaterialInventory(q for key, q in old.items() if key not in new),
                MaterialInventory(q for key, q in new.items() if key in old), year)
            installed_by = dict(item.get("installed_by", {}))
            if (not set(installed_by) <= {q.occurrence_id for q in flow.installed}
                    or not set(installed_by.values()) <= set(item["measure_ids"])):
                raise ValueError("Installing measures must name installed occurrences "
                                 "and measures of their stage")
            stages.append(RenovationStage(item["stage_id"], order, before, after,
                                         tuple(item["measure_ids"]), flow,
                                         tuple(item.get("incompatible_measure_ids", ())),
                                         tuple(MeasureQuantities.from_dict(q)
                                               for q in item.get("quantities", ())),
                                         tuple(sorted(installed_by.items())), year))
        parent = data.get("parent_snapshot_id")
        if stages and parent != stages[-1].before.sha256:
            raise ValueError("Parent snapshot does not match the final transition")
        links = {}
        for item in data.get("authoring_links", ()):
            order = item["after_stage"]
            if (isinstance(order, bool) or not isinstance(order, int)
                    or not 1 <= order <= len(stages) or order in links):
                raise ValueError("Each authoring link must follow one existing renovation stage")
            links[order] = AuthoringLink(order, BuildingSnapshot.from_dict(item["before"]),
                                        BuildingSnapshot.from_dict(item["after"]))
        for index, stage in enumerate(stages):
            following = stages[index + 1].before if index + 1 < len(stages) else self.snapshot()
            link = links.get(index + 1)
            if stage.after.sha256 == following.sha256:
                if link is not None:
                    raise ValueError("Unchanged lineage states must not have an authoring link")
            elif (link is None or link.before.sha256 != stage.after.sha256
                  or link.after.sha256 != following.sha256):
                raise ValueError("Lineage discontinuity requires a matching authoring link")
        ordered_links = tuple(links[order] for order in sorted(links))
        if ("material_history_requirements" in data
                and tuple(data["material_history_requirements"])
                != _material_history_requirements(ordered_links)):
            raise ValueError("Saved material history requirements differ from the authoring links")
        self._stages = tuple(stages)
        self._authoring_links = ordered_links
        self._material_flows = tuple(stage.material_flows for stage in stages)
        self._parent_snapshot_id = parent
        return self

    def renovate(self, *measures, year=None):
        """Apply a transactional ordered stage and return an independent same-type child.

        Measures are ``ResolvedMeasure`` records, Data ``RenovationMeasure`` records
        or bare Data operations; each operation type has one applier in
        ``renovation_apply.APPLIERS``. Explicit replacements create new occurrences
        even for identical products, unless the measure ``retains_existing`` the
        replaced unit (a window upgrade). Unchanged component IDs survive
        additions/removals and movement in the stack. A measure's ``installations``
        are added to the building and its ``quantities`` are kept on the stage.

        Parameters
        ----------
        *measures
            The measures of this step, applied in order.
        year : int, optional
            Calendar year in which the step takes place, such as 2027. Either
            every step of a building has a year or none has one, and years
            never decrease from one step to the next; two steps may share a
            year. The year is kept on the stage, its material flows and the
            saved lineage, so assessments can place each state in time.

        Returns
        -------
        Building
            A new building in the renovated state; this building is unchanged.

        Examples
        --------
        >>> staged = building.renovate(envelope, year=2027)  # doctest: +SKIP
        >>> staged = staged.renovate(heat_pump, year=2035)  # doctest: +SKIP
        >>> [stage.year for stage in staged.stages]  # doctest: +SKIP
        [2027, 2035]
        """
        from .renovation_apply import APPLIERS, ResolvedMeasure

        if not measures:
            raise ValueError("renovate requires at least one measure")
        year = _stage_year(year, self.stages)
        # Bare operations are labelled by their action and are not unique measures.
        named = [type(m) not in APPLIERS for m in measures]
        measures = tuple(ResolvedMeasure.of(m) for m in measures)
        selected_ids = [m.measure_id for m, is_named in zip(measures, named) if is_named]
        if len(set(selected_ids)) != len(selected_ids):
            raise ValueError("A renovation bundle cannot repeat a measure ID")
        previous_ids = {identifier for stage in self.stages for identifier in stage.measure_ids}
        excluded = {identifier for stage in self.stages
                    for identifier in stage.incompatible_measure_ids}
        if excluded.intersection(selected_ids):
            raise ValueError("A selected measure is incompatible with an earlier renovation")
        available = set(previous_ids)
        all_ids = previous_ids | set(selected_ids)
        for measure in measures:
            if set(measure.incompatible_measure_ids).intersection(all_ids):
                raise ValueError("Incompatible renovation measures selected")
            required = set(measure.requires_measure_ids)
            if not required <= available:
                raise ValueError("Renovation prerequisites must occur earlier: "
                                 + ", ".join(sorted(required - available)))
            available.add(measure.measure_id)
        before = self.snapshot()
        old_inventory = {q.occurrence_id: q for q in self.quantities()}
        child = self.copy()
        # Occurrences each measure creates, in order; a later measure of the same
        # stage may remove them again, so only surviving installations are kept.
        installed_by, seen = {}, set(old_inventory)
        for measure in measures:
            selected = set(measure.target_element_ids)
            if selected and not selected <= {e.identifier for e in child.elements}:
                raise ValueError("Renovation targets contain unknown physical elements")
            affected = set()
            for operation in measure.operations:
                affected |= APPLIERS[type(operation)](child, operation, measure, selected)
            if selected and affected != selected:
                raise ValueError("Some selected physical elements were not affected by the measure")
            replaced = set(measure.replaces_installations)
            child._installations = _validated_installations(
                (*(item for item in child.installations if item.family not in replaced),
                 *measure.installations))
            current = {q.occurrence_id for q in child.quantities()}
            installed_by.update((key, measure.measure_id) for key in current - seen)
            seen |= current
        new_inventory = {q.occurrence_id: q for q in child.quantities()}
        from .inventory import MaterialInventory

        stage_id, order = str(uuid4()), len(self.stages) + 1
        flows = MaterialFlows(stage_id, order,
            MaterialInventory(q for key, q in new_inventory.items() if key not in old_inventory),
            MaterialInventory(q for key, q in old_inventory.items() if key not in new_inventory),
            MaterialInventory(q for key, q in new_inventory.items() if key in old_inventory),
            year)
        incompatible = tuple(sorted({identifier for measure in measures
                                     for identifier in measure.incompatible_measure_ids}))
        quantities = tuple(m.quantities for m in measures if m.quantities is not None)
        installed_by = tuple(sorted((key, measure_id) for key, measure_id in installed_by.items()
                                    if key in new_inventory and key not in old_inventory))
        stage = RenovationStage(stage_id, order, before, child.snapshot(),
                                tuple(m.measure_id for m in measures), flows, incompatible,
                                quantities, installed_by, year)
        child._stages = (*self.stages, stage)
        child._material_flows = (*self.material_flows, flows)
        child._parent_snapshot_id = before.sha256
        return child

    def scene(self):
        """Export physical geometry while retaining available physical owner IDs.

        Returns
        -------
        dict
            Detached ``epsm.scene/1`` polygon data in metres and Z-up coordinates.
            Surface and opening metadata link to original physical elements.
            Zones whose use comes from ``zone_uses`` carry a ``zone_use`` entry
            (``source`` and ``occupancy_category``) in ``report['zones']``.

        Raises
        ------
        ValueError
            No geometry has been assigned, or supplied geometry is invalid.

        Notes
        -----
        Thermal readiness, construction assignments, HVAC, operation, weather
        and an installed engine are not required. Missing facade inputs mean
        zero glazing. The Building is unchanged and no file or service is read.

        Examples
        --------
        >>> from epsm_core import Building, Footprint
        >>> draft = Building.from_footprint(Footprint.rectangle(4, 3), storeys=1, storey_height_m=3)
        >>> draft.scene()['schema']
        'epsm.scene/1'
        """
        from .inspection import _building_scene_data

        return _building_scene_data(self)

    def resolve(self, weather, *, geometry_cache=None):
        """Capture and resolve a read-only view with explicit weather context.

        Requires complete authoring inputs and delegates to the existing pipeline.
        Passing Weather or ClimateSpec performs no weather-file I/O; a path is
        inspected by the existing conversion API. No engine is initialized.
        """
        return self.snapshot().resolve(weather, geometry_cache=geometry_cache)

    @logged_operation("building.spec.convert", level=10)
    def to_spec(self, weather, *, geometry_cache=None):
        """Convert physical inputs, optionally reusing a caller-owned GeometryCache.

        A supplied cache fingerprints installed sources once per process and returns
        detached working geometry. Omitting it retains uncached behavior. Material
        assignments and operation inputs are always taken from this Building.
        """
        from .building_adapter import to_spec

        return to_spec(self, weather, geometry_cache=geometry_cache)


def _installed_rc_at_least(minimum):
    """Whether an installed stable ``epsm_rc`` release is at least ``minimum``.

    Parameters
    ----------
    minimum : tuple of int
        Lowest accepted ``(major, minor, patch)`` release.

    Returns
    -------
    bool
        ``False`` when RC is missing, a pre-release or an unrecognised version,
        so an unknown adapter keeps Core's rejection instead of ignoring input.
    """
    from importlib.metadata import PackageNotFoundError, version

    try:
        release = version("epsm_rc").partition("+")[0].split(".")
    except PackageNotFoundError:
        return False
    return (len(release) == 3 and all(value.isdigit() for value in release)
            and tuple(map(int, release)) >= minimum)
