"""Physical material inventory, independent of solver zones and equivalent materials."""

from __future__ import annotations

import json
from dataclasses import dataclass

from epsm_data.contract import BOVERKET_REF, CARBON_REFERENCE, CARBON_REFERENCE_ID

from ._representation import bounded_summary


@dataclass(frozen=True)
class MaterialQuantity:
    """One installed material occurrence; unknown mass is never represented by zero.

    Installations keep their own quantity basis: ``area_m2``, ``count``, ``length_m``
    or ``capacity_kw`` (rated capacity of a heat generator), the others None.
    """

    occurrence_id: str
    material_id: str
    element_id: str
    component_id: str
    layer_id: str
    area_m2: float | None
    volume_m3: float | None
    mass_kg: float | None
    material: object | None = None
    material_name: str = ""
    role: str = ""
    count: float | None = None
    kind: str = "material"
    factor_refs: tuple[tuple[str, str], ...] = ()
    length_m: float | None = None
    capacity_kw: float | None = None

    def __repr__(self):
        return bounded_summary(type(self).__name__, material=self.material_id,
                               kind=self.kind, area_m2=self.area_m2, mass_kg=self.mass_kg)

    __str__ = __repr__

    def to_dict(self):
        return {
            "occurrence_id": self.occurrence_id,
            "material_id": self.material_id,
            "material_name": self.material_name,
            "element_id": self.element_id,
            "component_id": self.component_id,
            "layer_id": self.layer_id,
            "role": self.role,
            "area_m2": self.area_m2,
            "volume_m3": self.volume_m3,
            "mass_kg": self.mass_kg,
            "count": self.count, "length_m": self.length_m,
            "capacity_kw": self.capacity_kw, "kind": self.kind,
            "factor_refs": dict(self.factor_refs),
            "material": self.material.to_dict() if self.material is not None else None,
        }


class MaterialInventory(tuple):
    """Iterable material occurrences with explicit per-material aggregation."""

    def __repr__(self):
        return bounded_summary(type(self).__name__, occurrences=len(self))

    __str__ = __repr__

    def by_material(self):
        result = {}
        for row in self:
            group = result.setdefault(row.material_id, {
                "material_id": row.material_id, "material_name": row.material_name,
                "area_m2": 0.0, "volume_m3": 0.0, "mass_kg": 0.0, "count": 0.0,
                "occurrence_ids": [], "complete": True,
            })
            group["occurrence_ids"].append(row.occurrence_id)
            for field in ("area_m2", "volume_m3", "mass_kg", "count"):
                value = getattr(row, field)
                if value is None:
                    group[field] = None
                    if field != "count":
                        group["complete"] = False
                elif group[field] is not None:
                    group[field] += value
        return result

    def to_dict(self):
        return [row.to_dict() for row in self]


@dataclass(frozen=True)
class MaterialFlows:
    """One ordered physical intervention.

    ``year`` is the calendar year of the intervention when the renovation step
    is dated, otherwise None. Assessment settings still own the study period.
    """

    stage_id: str
    order: int
    installed: MaterialInventory
    removed: MaterialInventory
    retained: MaterialInventory
    year: int | None = None

    def __repr__(self):
        return bounded_summary(type(self).__name__, order=self.order, year=self.year,
                               installed=len(self.installed), removed=len(self.removed),
                               retained=len(self.retained))

    __str__ = __repr__

    @property
    def transition_id(self):
        return self.stage_id

    @property
    def added(self):
        return self.installed

    def to_dict(self):
        return {"stage_id": self.stage_id, "order": self.order, "year": self.year,
                "installed": self.installed.to_dict(), "removed": self.removed.to_dict(),
                "retained": self.retained.to_dict()}


def material_inventory(elements, equipment=(), installations=()):
    """Traverse physical assignments, counting only constituent material leaves.

    Installations are products outside the layered envelope, such as ductwork;
    their quantity is reported in its own unit and mass is never inferred.
    """
    from epsm_data.domain.element import WindowElement

    rows = []
    for element in elements:
        construction = element.construction
        if construction is None:
            raise ValueError(f"Element {element.identifier!r} has no construction")
        if isinstance(construction, WindowElement):
            refs = {}
            if construction.boverket_id is not None:
                refs[BOVERKET_REF] = str(construction.boverket_id)
            reference = construction.carbon_reference
            if reference is not None:
                refs[CARBON_REFERENCE_ID] = reference.identifier
                refs[CARBON_REFERENCE] = json.dumps(
                    reference.to_dict(), sort_keys=True, separators=(",", ":")
                )
            rows.append(MaterialQuantity(
                element.component_ids[0], construction.name, element.identifier,
                element.component_ids[0], "window", element.area_m2, None, None,
                material_name=construction.name, role=element.role.value, kind="window",
                factor_refs=tuple(refs.items()),
            ))
            continue
        for component, component_id in zip(construction.components, element.component_ids):
            for slot in component.layers:
                layer = slot.layer
                layer_id = f"{component_id}/layer:{slot.position}"
                for index, share in enumerate(layer.materials):
                    material = share.material
                    area = element.area_m2 * share.area_fraction
                    volume = area * share.thickness
                    rows.append(MaterialQuantity(
                        f"{layer_id}/material:{index}", material.json_id or str(material.uuid),
                        element.identifier, component_id, layer_id, area, volume,
                        volume * material.density if material.density is not None else None,
                        material, material.name, element.role.value,
                    ))
    for item in equipment:
        rows.append(MaterialQuantity(
            item.occurrence_id, item.product_id, "equipment." + item.identifier,
            item.occurrence_id, "equipment", None, None, None,
            material_name=item.description or item.product_id, role="equipment",
            count=item.count, kind="equipment", factor_refs=item.factor_refs,
        ))
    for item in installations:
        rows.append(MaterialQuantity(
            item.occurrence_id, item.product_id, "installation." + item.identifier,
            item.occurrence_id, "installation",
            item.quantity if item.unit == "m2" else None, None, item.mass_kg,
            material_name=item.description, role=item.product_id.split(".", 1)[0],
            count=item.quantity if item.unit == "item" else None, kind="installation",
            factor_refs=item.factor_refs,
            length_m=item.quantity if item.unit == "m" else None,
            capacity_kw=item.quantity if item.unit == "kW" else None,
        ))
    return MaterialInventory(rows)


def is_quantified(quantity):
    """Whether an occurrence has a quantity an assessment can use.

    Layered materials and windows need a mass. Equipment and installations are
    quantified by mass or by their own basis (count, length, area or capacity).
    """
    if quantity.mass_kg is not None:
        return True
    if quantity.kind in ("equipment", "installation"):
        return any(value is not None for value in (
            quantity.count, quantity.length_m, quantity.area_m2, quantity.capacity_kw))
    return False


@dataclass(frozen=True)
class InPlaceQuantity:
    """One material occurrence still installed, with the stage that installed it.

    Attributes
    ----------
    quantity : MaterialQuantity
        The installed occurrence, as in ``Building.quantities()``.
    installed_stage_id : str or None
        Renovation stage that installed it; None for the baseline building.
    installed_stage_order : int or None
        Order of that stage; None for the baseline building.
    installing_measure_id : str or None
        Measure that installed it, when the stage records one.
    installed_year : int or None
        Calendar year of that stage, for dated steps; None otherwise.
    """

    quantity: MaterialQuantity
    installed_stage_id: str | None = None
    installed_stage_order: int | None = None
    installing_measure_id: str | None = None
    installed_year: int | None = None

    def __repr__(self):
        return bounded_summary(type(self).__name__, material=self.quantity.material_id,
                               stage=self.installed_stage_id, mass_kg=self.quantity.mass_kg)

    __str__ = __repr__

    def to_dict(self):
        return {**self.quantity.to_dict(), "installed_stage_id": self.installed_stage_id,
                "installed_stage_order": self.installed_stage_order,
                "installing_measure_id": self.installing_measure_id,
                "installed_year": self.installed_year}


class EndOfLifeInventory(tuple):
    """Every material occurrence still in place, ready for end-of-life accounting.

    Notes
    -----
    Rows are :class:`InPlaceQuantity`. Material removed by an earlier renovation stage
    is not here: it is in that stage's ``material_flows.removed``. Unknown masses stay
    None and make the totals incomplete rather than zero.
    """

    def __repr__(self):
        return bounded_summary(type(self).__name__, occurrences=len(self),
                               mass_kg=self.total_mass_kg, complete=self.complete)

    __str__ = __repr__

    @property
    def quantities(self):
        """The rows as a plain :class:`MaterialInventory`."""
        return MaterialInventory(row.quantity for row in self)

    @property
    def complete(self):
        """Whether every row is quantified (see :func:`is_quantified`)."""
        return all(is_quantified(row.quantity) for row in self)

    @property
    def total_mass_kg(self):
        """Sum of known masses in kg; products counted by another basis add nothing."""
        return sum(row.quantity.mass_kg or 0.0 for row in self)

    def by_material(self):
        """Aggregate area, volume, mass and count per material, as ``quantities().by_material()``."""
        return self.quantities.by_material()

    def by_stage(self):
        """Aggregate mass and occurrence count by installing stage (None = baseline)."""
        result = {}
        for row in self:
            group = result.setdefault(row.installed_stage_id, {
                "installed_stage_id": row.installed_stage_id,
                "installed_stage_order": row.installed_stage_order,
                "installed_year": row.installed_year,
                "mass_kg": 0.0, "occurrences": 0, "complete": True,
            })
            group["occurrences"] += 1
            group["complete"] = group["complete"] and is_quantified(row.quantity)
            group["mass_kg"] += row.quantity.mass_kg or 0.0
        return result

    def to_dict(self):
        return [row.to_dict() for row in self]


def end_of_life_inventory(inventory, stages):
    """Attach the installing stage to each occurrence of a current inventory.

    Parameters
    ----------
    inventory : MaterialInventory
        Occurrences installed now.
    stages : sequence of RenovationStage
        The building's renovation stages up to this state, in order.

    Returns
    -------
    EndOfLifeInventory
        One row per occurrence, with the latest stage that installed it.
    """
    installed = {}
    for stage in sorted(stages, key=lambda s: s.order):
        for row in stage.material_flows.installed:
            installed[row.occurrence_id] = stage
    rows = []
    for row in inventory:
        stage = installed.get(row.occurrence_id)
        rows.append(InPlaceQuantity(
            row,
            stage.stage_id if stage else None,
            stage.order if stage else None,
            stage.installing_measure(row.occurrence_id) if stage else None,
            getattr(stage, "year", None),
        ))
    return EndOfLifeInventory(rows)
