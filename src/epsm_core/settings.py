# File: settings.py
# Purpose: Engine controls, separate from the physical building description.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Sanjay Somanath
# License: MIT; see the project-root LICENSE for the full permission and warranty terms.
# Author: Sanjay Somanath <sanjay.somanath@chalmers.se>
# Project PI: Alexander Hollberg
# Computational Sustainable Design Group
# Research Area of Sustainable Built Environments
# Chalmers University of Technology, Gothenburg
# Date created: 2026-09-06 (documentation-header creation; not original file creation)
# Date modified: 2026-12-01
# Changelog:
#   2026-12-01 - Expose warm-up day limits and convergence tolerances; raise maximum to 50 (#90).
#   2026-09-11 - Replace niche engine controls with normalized typed hourly output requests.
#   2026-09-06 - Document settings interfaces, examples, constraints and processing rationale.

"""Engine controls, separate from the physical building description.

Notes
-----
Normalized output additions are separate from the physical building specification and
contribute to run identity. Warm-up limits and convergence tolerances are configurable;
the remaining simulation settings are fixed for annual Ideal Loads UBEM.

Examples
--------
Example::

    from epsm_core.settings import CompilerSettings

    settings = CompilerSettings()
"""

from pydantic import Field, field_validator, model_validator

from .specs.base import Spec


class HourlyOutputRequest(Spec):
    """Additional hourly EnergyPlus variable; use a specific key for surface outputs."""

    name: str
    key: str = "*"

    @field_validator("name", "key")
    @classmethod
    def normalize(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Output name and key must be nonempty")
        return value.upper()


class CompilerSettings(Spec):
    """Engine controls for the annual Ideal Loads UBEM configuration.

    Attributes
    ----------
    hourly_outputs : tuple of HourlyOutputRequest
        Additional hourly variables. Default: none.
    maximum_number_of_warmup_days : int
        EnergyPlus ``Building`` warm-up limit. A zone that has not converged by then
        fails the run with ``WARMUP_CONVERGENCE_FAILURE``. Default: ``50``.
    minimum_number_of_warmup_days : int
        Warm-up days always simulated before convergence is checked. Default: ``1``.
    loads_convergence_tolerance_value : float
        Fractional load change allowed between warm-up days, in (0, 0.5]. Default: ``0.04``.
    temperature_convergence_tolerance_value : float
        Zone temperature change allowed between warm-up days in °C, in (0, 0.5].
        Default: ``0.4``.

    Notes
    -----
    Warm-up stops as soon as every zone converges, so raising the maximum does not change
    results for runs that already converged within the lower limit. All fields contribute
    to run identity.
    """

    hourly_outputs: tuple[HourlyOutputRequest, ...] = ()
    maximum_number_of_warmup_days: int = Field(default=50, ge=1)
    minimum_number_of_warmup_days: int = Field(default=1, ge=1)
    loads_convergence_tolerance_value: float = Field(default=0.04, gt=0, le=0.5)
    temperature_convergence_tolerance_value: float = Field(default=0.4, gt=0, le=0.5)

    @field_validator("hourly_outputs")
    @classmethod
    def normalize(cls, requests):
        return tuple(sorted(set(requests), key=lambda request: (request.name, request.key)))

    @model_validator(mode="after")
    def check_warmup_bounds(self):
        if self.minimum_number_of_warmup_days > self.maximum_number_of_warmup_days:
            raise ValueError("minimum_number_of_warmup_days exceeds maximum_number_of_warmup_days")
        return self
