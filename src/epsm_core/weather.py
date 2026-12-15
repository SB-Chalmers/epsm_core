# File: weather.py
# Purpose: Local EPW metadata and checksum handling. Never fetches weather implicitly.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Sanjay Somanath
# License: MIT; see the project-root LICENSE for the full permission and warranty terms.
# Author: Sanjay Somanath <sanjay.somanath@chalmers.se>
# Project PI: Alexander Hollberg
# Computational Sustainable Design Group
# Research Area of Sustainable Built Environments
# Chalmers University of Technology, Gothenburg
# Date created: 2026-09-06 (documentation-header creation; not original file creation)
# Date modified: 2026-10-14
# Changelog:
#   2026-10-14 - Preserve AMY calendars and immutable source/quality receipts.
#   2026-09-11 - Validate required EPW fields without climate-specific substitutions.
#   2026-09-06 - Document weather interfaces, examples, constraints and processing rationale.

"""Local EPW metadata and checksum handling. Never fetches weather implicitly.

Notes
-----
Only local EPW files are read. Location parsing and SHA-256 identity are separate from
full hourly-calendar validation. Calendar labels use local standard time with no
daylight-saving discontinuities, including the selected leap-year day when applicable.

Examples
--------
Example::

    from epsm_core.weather import hourly_axis

    assert len(hourly_axis(2024)) == 8784
"""

import csv
import hashlib
import json
from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

from ._representation import bounded_summary
from .specs import ClimateSpec


@dataclass(frozen=True, init=False)
class Weather:
    """Explicit EPW, calendar and copied provenance, outside physical buildings.

    ``provenance`` returns a detached JSON dictionary. It can retain acquisition
    methods, reconstruction warnings and quality reports without importing the
    weather provider. Construction from a ClimateSpec performs no file I/O.
    """

    climate: ClimateSpec
    _provenance_json: str = field(repr=False, default="{}")

    def __init__(self, climate, *, provenance=None):
        if not isinstance(climate, ClimateSpec):
            climate = ClimateSpec.model_validate(climate)
        metadata = {} if provenance is None else provenance
        if not isinstance(metadata, dict):
            raise TypeError("Weather provenance must be a JSON dictionary")
        _validate_metadata_keys(metadata)
        encoded = json.dumps(metadata, sort_keys=True, allow_nan=False)
        if "epw_sha256" in metadata and metadata["epw_sha256"] != climate.weather_sha256:
            raise ValueError("Weather provenance fingerprint does not match the EPW")
        object.__setattr__(self, "climate", climate)
        object.__setattr__(self, "_provenance_json", encoded)

    def __repr__(self):
        return bounded_summary(type(self).__name__, calendar_year=self.calendar_year,
                               fingerprint=self.sha256[:12]) + "; try .validate() or .climate"

    __str__ = __repr__

    @classmethod
    def from_epw(cls, path, *, calendar_year=None, provenance=None, provenance_path=None):
        """Read a local EPW and capture its content identity.

        Parameters
        ----------
        path : str or Path
            Local EPW file. This method reads the file without network access.
        calendar_year : int, optional
            Simulation calendar override. When omitted, a single complete-year
            DATA PERIODS header with explicit years selects its AMY year.
            Undated or composite TMY periods use 2023. Pass an explicit leap
            year when using a leap-year TMY; source row years are not inferred.
        provenance : dict, optional
            Portable source and quality metadata, copied into this object.
            If supplied, ``epw_sha256`` must match the weather fingerprint.
        provenance_path : str or Path, optional
            Explicit UTF-8 JSON receipt to read, for example the smhi2epw
            ``.epw.json`` sidecar. Its ``epw_sha256`` must match this file.
            Cannot be combined with ``provenance``; sidecars are not discovered
            implicitly. Capturing a receipt does not establish weather accuracy.

        Returns
        -------
        Weather
            Captured location, calendar and fingerprint. Call ``validate()``
            to check the complete hourly calendar before use.
        """
        if calendar_year is None:
            calendar_year = _declared_amy_year(path) or 2023
        if provenance_path is not None:
            if provenance is not None:
                raise ValueError("Supply provenance or provenance_path, not both")
            provenance = json.loads(Path(provenance_path).read_text(encoding="utf-8"))
            if not isinstance(provenance, dict) or "epw_sha256" not in provenance:
                raise ValueError("Weather receipt requires an epw_sha256 fingerprint")
        return cls(climate_from_epw(path, calendar_year=calendar_year), provenance=provenance)

    @property
    def provenance(self):
        """Return detached source/quality metadata without reading any files."""
        return json.loads(self._provenance_json)

    @property
    def path(self):
        return Path(self.climate.epw_path)

    @property
    def sha256(self):
        return self.climate.weather_sha256

    @property
    def calendar_year(self):
        return self.climate.calendar_year

    def validate(self):
        if file_sha256(self.path) != self.sha256:
            raise ValueError("Weather content changed after its fingerprint was captured")
        validate_epw_calendar(self.path, self.calendar_year)
        return self

    def to_dict(self):
        """Copy portable metadata, preserving provenance with the EPW identity."""
        value = self.climate.model_dump(mode="json")
        if self.provenance:
            value["provenance"] = self.provenance
        return value

    @classmethod
    def from_dict(cls, value):
        """Restore captured metadata without reading files, including legacy values."""
        value = dict(value)
        provenance = value.pop("provenance", None)
        return cls(ClimateSpec.model_validate(value), provenance=provenance)


def _validate_metadata_keys(value):
    """Reject JSON keys that serialization would silently coerce or collide."""
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise TypeError("Weather provenance keys must be strings")
        for nested in value.values():
            _validate_metadata_keys(nested)
    elif isinstance(value, (list, tuple)):
        for nested in value:
            _validate_metadata_keys(nested)


def _declared_amy_year(path):
    """Read an unambiguous full-year AMY period without interpreting TMY rows."""
    return _header(path).declared_year


def _header(path):
    """Parse the eight EPW header lines with the shared smhi2epw reader."""
    from smhi2epw import read_epw_header
    from smhi2epw.errors import Smhi2EpwError

    try:
        return read_epw_header(path)
    except Smhi2EpwError as error:
        raise ValueError(str(error)) from error


def file_sha256(path):
    """Hash a local file in bounded memory using SHA-256.

    Parameters
    ----------
    path : str or Path
        Local input file path; the operation never downloads missing input.

    Returns
    -------
    str
        Lowercase 64-character hexadecimal digest.

    Notes
    -----
    Reads 1 MiB blocks without modifying the file. Filesystem errors propagate; nothing is
    downloaded.

    Examples
    --------
    Example::

        from epsm_core.weather import file_sha256

        from tempfile import TemporaryDirectory
        from pathlib import Path

        with TemporaryDirectory() as folder:
            path = Path(folder) / "sample"
            path.write_bytes(b"abc")
            digest = file_sha256(path)
        assert (
            digest == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        )
    """

    # 1. Hash a local file in bounded memory using SHA-256.
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def climate_from_epw(path, *, calendar_year=2023):
    """Read EPW location metadata and bind it to the file's checksum.

    Parameters
    ----------
    path : str or Path
        Local input file path; the operation never downloads missing input.
    calendar_year : int
        Gregorian year used for complete hourly calendar alignment. Default: ``2023``.

    Returns
    -------
    ClimateSpec
        Absolute weather path, location and selected calendar year.

    Raises
    ------
    ValueError
        Rejected conditions: missing or malformed EPW header lines.

    Notes
    -----
    Only the eight header lines are parsed here, by ``smhi2epw.read_epw_header``.
    A complete hourly calendar is checked separately by validate_epw_calendar
    before simulation.

    Examples
    --------
    Replace example paths with existing local inputs; output paths must be writable.

    Example::

        from epsm_core.weather import climate_from_epw

        climate = climate_from_epw("data/weather/local.epw", calendar_year=2023)
    """

    # 1. Read EPW location metadata and bind it to the file's checksum.
    path = Path(path).resolve()
    location = _header(path).location
    return ClimateSpec(
        epw_path=str(path),
        weather_sha256=file_sha256(path),
        latitude_deg=location.latitude,
        longitude_deg=location.longitude,
        time_zone_hours=location.time_zone,
        elevation_m=location.elevation,
        calendar_year=calendar_year,
    )


def hourly_axis(year):
    """Construct a full local-standard-time axis with hour-start labels.

    Parameters
    ----------
    year : int
        Gregorian year used for complete hourly calendar alignment.

    Returns
    -------
    numpy.ndarray
        datetime64[h] labels, including 8784 hours in leap years.

    Notes
    -----
    There are no daylight-saving jumps. EPW interval-ending timestamps are aligned to these
    labels during validation.

    Examples
    --------
    Example::

        from epsm_core.weather import hourly_axis

        assert len(hourly_axis(2024)) == 8784
    """
    # 1. Construct a full local-standard-time axis with hour-start labels.
    import numpy as np

    return np.arange(
        np.datetime64(f"{year}-01-01T00", "h"),
        np.datetime64(f"{year + 1}-01-01T00", "h"),
        np.timedelta64(1, "h"),
    )


def validate_epw_calendar(path: str | Path | IO[str], year: int) -> dict:
    """Require exactly one EPW interval for every hour of the chosen year.

    Parameters
    ----------
    path : str, Path or readable text stream
        Local file or an explicitly captured EPW text stream at its first header.
        Streams remain open and are consumed from their current position. The
        operation never downloads missing input or opens a path for a stream.
    year : int
        Gregorian year used for complete hourly calendar alignment.

    Returns
    -------
    dict
        Calendar year, hour count, time basis and relevant original headers.

    Raises
    ------
    ValueError
        Rejected conditions: malformed headers or hourly rows; rows that are not
        hourly interval-ending records (1–24, minute 0 or 60); values out of their
        physical range; a missing value in a field EnergyPlus needs; a calendar that
        does not cover ``year`` hour by hour.

    Notes
    -----
    Reading and validation use the shared EPSM reader, ``smhi2epw.read_epw`` with
    ``require=ENERGYPLUS_REQUIRED_FIELDS``. TMY source years are ignored. Month/day/hour
    order must match the target calendar exactly; EPW hours are 1-24 and minutes may be
    0 or 60, used consistently.

    A file that passed for a year is not parsed again while its content is
    unchanged: the result is kept per SHA-256 of the file and year (the last 32
    files), so preparing many cases with one weather file reads it once. Streams
    are always parsed.

    Examples
    --------
    Replace example paths with existing local inputs; output paths must be writable.

    Example::

        from epsm_core.weather import validate_epw_calendar

        calendar = validate_epw_calendar("data/weather/local.epw", 2023)
    """
    if isinstance(path, (str, Path)):
        # A study validates the same file for every case: check each content once.
        key = (file_sha256(path), int(year))
        if key not in _CALENDAR_CHECKS:
            _CALENDAR_CHECKS[key] = _check_epw_calendar(path, year)
            while len(_CALENDAR_CHECKS) > _CALENDAR_CHECK_LIMIT:
                _CALENDAR_CHECKS.popitem(last=False)
        else:
            _CALENDAR_CHECKS.move_to_end(key)
        return deepcopy(_CALENDAR_CHECKS[key])
    return _check_epw_calendar(path, year)


#: Passed calendar checks by (EPW SHA-256, year). A failed check is never stored.
_CALENDAR_CHECKS = OrderedDict()
_CALENDAR_CHECK_LIMIT = 32


def _check_epw_calendar(path, year):
    # 1. Require exactly one EPW interval for every hour of the chosen year.
    from smhi2epw import read_epw
    from smhi2epw.errors import Smhi2EpwError
    from smhi2epw.reader import ENERGYPLUS_REQUIRED_FIELDS

    try:
        frame = read_epw(path, calendar_year=year, require=ENERGYPLUS_REQUIRED_FIELDS)
    except Smhi2EpwError as error:
        raise ValueError(str(error)) from error
    headers = list(csv.reader(frame.attrs["header"]))
    return dict(
        calendar_year=year,
        hour_count=len(frame),
        time_basis="local_standard_time",
        leap_header=headers[4],
        data_periods=headers[7],
    )
