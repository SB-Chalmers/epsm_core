"""Core retains physical converters after definition selection moves to Data."""

import importlib

import pytest

import epsm_core


@pytest.mark.parametrize('module,names', [
    ('epsm_core', ('load_sveby_spec', 'load_sveby_residential_v2', 'load_sveby_office_v1',
                   'load_sveby_school_v1', 'load_dhw_profile', 'load_generic_other_v1')),
    ('epsm_core.standards', ('load_sveby_spec', 'load_sveby_residential_v2')),
    ('epsm_core.nonresidential', ('load_sveby_office_v1', 'load_sveby_school_v1')),
    ('epsm_core.dhw', ('load_dhw_profile',)),
    ('epsm_core.generic_programme', ('load_generic_other_v1',)),
])
def test_redundant_definition_selectors_are_removed(module, names):
    public = importlib.import_module(module)
    assert not any(hasattr(public, name) for name in names)


def test_advanced_physical_converters_remain_public():
    for module, name in (('standards', 'SvebyResidentialSpec'),
                         ('nonresidential', 'SvebyNonResidentialSpec'),
                         ('dhw', 'DHWProfileSpec'),
                         ('generic_programme', 'GenericOtherProgramme')):
        assert getattr(importlib.import_module(f'epsm_core.{module}'), name)


def test_top_level_is_the_short_list():
    assert set(epsm_core.__all__) == {
        'Building', 'BuildingSnapshot', 'Weather', 'Footprint', 'Readiness',
        'SimulationResult', 'engine', 'Engine', 'available_engines', 'apply_delivery',
    }
    assert not hasattr(epsm_core, 'GeometrySpec')


def test_illustrative_preset_keeps_original_physical_operation():
    import hashlib

    # Captured from pre-cleanup Core f9d785a's existing illustrative preset.
    operation = epsm_core.Building(preset='illustrative-reference').operation
    assert hashlib.sha256(operation.model_dump_json().encode()).hexdigest() == (
        'f8a1cabfcb5f2ba5c859a3b27519c3f482016c3b396615d89f3190c7897aca9a'
    )


def test_footprint_and_engine_print_one_short_line_with_a_next_step():
    from epsm_core import Footprint, engine

    ring = tuple((float(i), float(i * i)) for i in range(400))
    for text in (repr(Footprint(exterior=ring)), repr(engine('energyplus', energyplus='/x' * 200))):
        assert '; try ' in text and len(text) <= 160 and '\n' not in text


def test_missing_energyplus_and_weather_printout_name_the_next_step(monkeypatch, synthetic_weather):
    import shutil

    import pytest

    from epsm_core import Weather
    from epsm_core.compiler import EnergyPlusCompiler

    monkeypatch.delenv("ENERGYPLUS_EXE", raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(FileNotFoundError) as caught:
        EnergyPlusCompiler()
    message = str(caught.value)
    for part in ("energyplus.net/downloads", "ENERGYPLUS_EXE", "energyplus=", "epsm_rc"):
        assert part in message

    shown = repr(Weather.from_epw(synthetic_weather))
    assert "\n" not in shown and len(shown) <= 160
    assert shown.endswith("; try .validate() or .climate")


def test_engines_have_one_short_name_each():
    import pytest

    from epsm_core import Building, engine

    for unknown in ("eplus", "foo"):
        with pytest.raises(ValueError, match="Choose one of: 'energyplus'"):
            engine(unknown)
    building = Building(preset="illustrative-reference")
    assert building.readiness(engine="rc").ready == building.readiness(engine="epsm_rc").ready
    with pytest.raises(ValueError, match="use 'rc' or 'energyplus'"):
        building.readiness(engine="eplus")
