"""One interface for every simulation engine: a Core Building in, results out.

Every engine is an object with a ``name``, a ``check`` method that reports
readiness without running anything, and a ``run`` method that returns a
:class:`~epsm_core.results.SimulationResult`. EnergyPlus ships with Core.
Other engines, such as epsm_rc, register a factory under the
``epsm_core.engines`` entry-point group, so Core never imports them.

Examples
--------
>>> from epsm_core import engine
>>> energyplus = engine("energyplus")
>>> energyplus.name
'energyplus'
"""

from __future__ import annotations

import tempfile
from importlib.metadata import entry_points
from typing import Protocol, runtime_checkable

__all__ = ["ENTRY_POINT_GROUP", "EnergyPlusEngine", "Engine", "available_engines", "engine"]

ENTRY_POINT_GROUP = "epsm_core.engines"
"""Entry-point group under which installed packages register engine factories."""

#: ``"rc"`` is what researchers write; ``"epsm_rc"`` is the name results store.
_ALIASES = {"rc": "epsm_rc"}


@runtime_checkable
class Engine(Protocol):
    """What every simulation engine provides.

    Attributes
    ----------
    name : str
        Engine name, as accepted by ``Building.readiness(engine=...)``.
    assumptions : tuple of str
        Plain-language modelling assumptions of this engine as configured,
        one per line, for reporting next to its results.

    Notes
    -----
    ``check`` never starts a simulation. ``run`` refuses a building that
    ``check`` reports as not ready, so the two always agree. Both accept a
    ``Building`` or a ``BuildingSnapshot``; neither changes its input.
    Engine-specific options (an EnergyPlus executable, RC settings) are given
    when the engine object is created, not on each call.
    """

    name: str
    assumptions: tuple[str, ...]

    def check(self, building, *, weather=None):
        """Return the building's ``Readiness`` for this engine."""
        ...

    def run(self, building, *, weather, directory=None):
        """Simulate one year and return a ``SimulationResult``."""
        ...


def _as_building(building):
    from .building import BuildingSnapshot

    return building.to_building() if isinstance(building, BuildingSnapshot) else building


class EnergyPlusEngine:
    """EnergyPlus behind the shared engine interface.

    Parameters
    ----------
    energyplus : path-like, optional
        EnergyPlus executable. By default ``ENERGYPLUS_EXE`` or the one on PATH.
    settings : RunnerSettings, optional
        Runner settings passed to :class:`~epsm_core.runner.EnergyPlusRunner`.
    **options
        Further keyword arguments for ``EnergyPlusRunner.run``.

    Examples
    --------
    >>> from epsm_core import Building
    >>> from epsm_core.engines import EnergyPlusEngine
    >>> EnergyPlusEngine().check(Building.empty()).ready
    False
    """

    name = "energyplus"
    assumptions = ("EnergyPlus whole-building simulation of the building's own zoning, "
                   "geometry and HVAC, compiled by epsm_core",)

    def __init__(self, energyplus=None, *, settings=None, **options):
        self.energyplus = energyplus
        self.settings = settings
        self.options = options

    def __repr__(self):
        path = str(self.energyplus) if self.energyplus is not None else None
        if path is not None and len(path) > 60:
            path = "…" + path[-59:]
        return f"EnergyPlusEngine(energyplus={path!r}; try .check(building), then .run(...))"

    def check(self, building, *, weather=None):
        """Report whether EnergyPlus can simulate this building.

        Parameters
        ----------
        building : Building or BuildingSnapshot
            The building state to check.
        weather : Weather or path-like, optional
            Weather to check alongside the building.

        Returns
        -------
        Readiness
            Missing inputs and unsupported features; true when ready.
        """
        return _as_building(building).readiness(engine=self.name)

    def run(self, building, *, weather, directory=None):
        """Simulate one year with EnergyPlus.

        Parameters
        ----------
        building : Building or BuildingSnapshot
            The building state to simulate.
        weather : Weather or path-like
            Complete annual EPW.
        directory : path-like, optional
            Where EnergyPlus writes its files. By default a new temporary
            directory, which is kept so the result's artifact paths stay valid.

        Returns
        -------
        SimulationResult
            Hourly and annual results in the shared Core format.

        Raises
        ------
        ValueError
            The building or weather is not ready for EnergyPlus.
        """
        from .building_adapter import run_building

        if directory is None:
            directory = tempfile.mkdtemp(prefix="epsm-energyplus-")
        return run_building(building, weather=weather, directory=directory,
                            energyplus=self.energyplus, settings=self.settings,
                            **self.options)


def _registered():
    return {entry.name: entry for entry in entry_points(group=ENTRY_POINT_GROUP)}


def available_engines():
    """Names of the engines that can be created in this environment.

    Returns
    -------
    tuple of str
        ``"energyplus"`` and every installed engine registered under
        ``epsm_core.engines``, sorted.

    Examples
    --------
    >>> from epsm_core import available_engines
    >>> "energyplus" in available_engines()
    True
    """
    return tuple(sorted({"energyplus", *_registered()}))


def engine(name, **options):
    """Create a simulation engine by name.

    Parameters
    ----------
    name : str
        ``"energyplus"``, ``"rc"`` (short for ``"epsm_rc"``) or the name of
        any other installed engine.
    **options
        Engine-specific options, passed to the engine's factory.

    Returns
    -------
    Engine
        An object with ``name``, ``check()`` and ``run()``.

    Raises
    ------
    ValueError
        No engine of that name is installed.
    TypeError
        The registered factory did not return an ``Engine``.

    Examples
    --------
    >>> from epsm_core import engine
    >>> engine("energyplus").name
    'energyplus'
    """
    key = _ALIASES.get(name, name)
    if key == "energyplus":
        return EnergyPlusEngine(**options)
    entry = _registered().get(key)
    if entry is None:
        hint = (" Install epsm_rc to use it (pip install epsm_rc), or pass "
                "engine=\"energyplus\" for an installed EnergyPlus."
                if key == "epsm_rc" else "")
        short = {stored: given for given, stored in _ALIASES.items()}
        choices = ", ".join(repr(short.get(n, n)) for n in available_engines())
        raise ValueError(f"No simulation engine named {name!r} is installed.{hint} "
                         f"Choose one of: {choices}")
    created = entry.load()(**options)
    if not isinstance(created, Engine):
        raise TypeError(f"Engine factory {entry.value!r} did not return an engine "
                        "with name, check() and run()")
    return created
