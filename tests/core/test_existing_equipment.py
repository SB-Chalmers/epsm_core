"""The heat generator and ventilation unit a building already has, and their removal."""

import pytest
from epsm_data import Catalogue, RenovationCatalogue
from epsm_data.renovation.candidates import Product

from epsm_core import Building, BuildingSnapshot
from epsm_core.measures import (
    apply_candidates,
    existing_equipment,
    with_existing_equipment,
)

candidates = pytest.importorskip("epsm_data.renovation.candidates")
if not hasattr(candidates, "HeatingSwap"):
    pytest.skip("needs epsm_data with the heat-pump measure", allow_module_level=True)

DVUT = -16.0


class Renovations:
    """The released catalogue, with existing equipment where Data does not have it yet."""

    def __init__(self, catalogue):
        self.catalogue = catalogue

    def __iter__(self):
        return iter(self.catalogue)

    def get(self, candidate_id):
        return self.catalogue.get(candidate_id)

    def existing_equipment(self):
        if hasattr(self.catalogue, "existing_equipment"):
            return self.catalogue.existing_equipment()
        new = {p.product_id: p for c in self.catalogue for p in c.products}
        return {
            "heat_generator.district_heating_substation": Product(
                "heat_generator.district_heating_substation", "District-heating substation",
                "heating_capacity_kw", "kW", mass_kg_per_unit=4.0, boverket_id="6000000221"),
            "fan.exhaust_300": new["fan.exhaust_300"],
            "ahu.ftx_300": new["ahu.ftx_300"],
        }

    def existing_heat_generator(self, carrier, fuel=None):
        if hasattr(self.catalogue, "existing_heat_generator"):
            return self.catalogue.existing_heat_generator(carrier, fuel=fuel)
        return {"district_heat": "heat_generator.district_heating_substation"}.get(carrier)


@pytest.fixture(scope="module")
def library():
    return Catalogue.load()


@pytest.fixture(scope="module")
def renovations(library):
    return Renovations(RenovationCatalogue.load(library))


@pytest.fixture
def existing(library):
    return Building(
        preset="illustrative-reference",
        construction_set=library.get("mf_se03", state="existing").construction_set)


def test_existing_generator_is_sized_like_its_replacement(existing, renovations):
    found = with_existing_equipment(existing, renovations, design_outdoor_temperature_c=DVUT)
    generator = next(i for i in found.installations if i.family == "heat_generator")
    heat_pump = apply_candidates(existing, renovations.get("install_heat_pump.air_water"),
                                 design_outdoor_temperature_c=DVUT)
    new = next(i for i in heat_pump.installations if i.family == "heat_pump")
    assert generator.unit == "kW"
    assert generator.quantity == pytest.approx(new.quantity)
    assert generator.candidate_id is None
    rows = {q.role: q for q in found.quantities() if q.kind == "installation"}
    assert rows["heat_generator"].capacity_kw == pytest.approx(generator.quantity)
    assert not found.stages


def test_existing_ventilation_unit_follows_the_topology(existing, renovations):
    topology = existing.hvac.airflow.topology
    found, _ = existing_equipment(existing, renovations)
    families = {i.family for i in found}
    assert families == ({"fan"} if topology == "F" else {"ahu"} if topology in ("FT", "FTX")
                        else set())
    for item in found:
        assert item.unit == "item" and item.quantity >= 1


def test_generator_is_left_out_without_a_design_temperature(existing, renovations, caplog):
    found, notes = existing_equipment(existing, renovations)
    assert "heat_generator" not in {i.family for i in found}
    assert any("design_outdoor_temperature_c" in note for note in notes)
    with caplog.at_level("WARNING", logger="epsm_core.measures"):
        with_existing_equipment(existing, renovations)
    assert any(getattr(r, "epsm_event", "") == "existing_equipment.left_out"
               for r in caplog.records)


def test_a_heat_pump_removes_the_existing_generator(existing, renovations):
    found = with_existing_equipment(existing, renovations, design_outdoor_temperature_c=DVUT)
    renovated = apply_candidates(found, renovations.get("install_heat_pump.air_water"),
                                 design_outdoor_temperature_c=DVUT)
    flows = renovated.stages[0].material_flows
    assert [q.role for q in flows.removed if q.kind == "installation"] == ["heat_generator"]
    assert "heat_pump" in {q.role for q in flows.installed}
    assert "heat_generator" not in {i.family for i in renovated.installations}
    in_place = {row.quantity.role for row in renovated.end_of_life_quantities()}
    assert "heat_pump" in in_place and "heat_generator" not in in_place


def test_a_ventilation_upgrade_removes_the_existing_unit(existing, renovations):
    found = with_existing_equipment(existing, renovations, design_outdoor_temperature_c=DVUT)
    old = {i.occurrence_id for i in found.installations if i.family in ("fan", "ahu")}
    if not old:
        pytest.skip("the reference building has natural ventilation")
    upgrade = next(c for c in renovations if c.measure_type == "upgrade_ventilation"
                   and found.hvac.airflow.topology in c.payload.from_ventilation)
    renovated = apply_candidates(found, upgrade)
    removed = {q.occurrence_id for q in renovated.stages[0].material_flows.removed}
    assert old <= removed


def test_existing_equipment_survives_snapshots(existing, renovations):
    found = with_existing_equipment(existing, renovations, design_outdoor_temperature_c=DVUT)
    restored = Building.from_snapshot(BuildingSnapshot.from_dict(found.snapshot().to_dict()))
    assert restored.installations == found.installations


def test_equipment_is_recorded_once_and_only_before_renovation(existing, renovations):
    found = with_existing_equipment(existing, renovations, design_outdoor_temperature_c=DVUT)
    with pytest.raises(ValueError, match="already records"):
        with_existing_equipment(found, renovations, design_outdoor_temperature_c=DVUT)
    staged = apply_candidates(existing, renovations.get("insulate_wall.stone_wool_200"))
    with pytest.raises(ValueError, match="before any stage"):
        with_existing_equipment(staged, renovations, design_outdoor_temperature_c=DVUT)
