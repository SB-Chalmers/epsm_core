"""Small Matplotlib renderers for Core results.

Matplotlib is optional: install ``epsm_core[results]``. Nothing here changes
global Matplotlib settings, shows, saves or closes a figure.
"""

from __future__ import annotations

import numpy as np

__all__ = ["plot_result"]

KINDS = ("hourly", "monthly")


def _pyplot():
    try:
        import matplotlib.pyplot as plt
    except ImportError as error:  # pragma: no cover - depends on the environment
        raise ImportError("Plotting needs Matplotlib: pip install 'epsm_core[results]'") from error
    return plt


def plot_result(result, kind="monthly", *, signal="space_heating_demand_kwh", ax=None):
    """Draw one hourly signal of a simulation result.

    Parameters
    ----------
    result : SimulationResult
        The result to draw.
    kind : {"monthly", "hourly"}
        ``"monthly"`` draws monthly sums as bars (energy signals); ``"hourly"``
        draws the hourly series as a line.
    signal : str
        Name of an hourly series, for example ``"space_heating_demand_kwh"``.
    ax : matplotlib.axes.Axes, optional
        Axis to draw on. A new figure is created when omitted.

    Returns
    -------
    matplotlib.figure.Figure
        The figure holding the plot. Hours with missing values are left out of
        monthly sums and shown as gaps in the hourly line.

    Raises
    ------
    ValueError
        Unknown ``kind`` or ``signal``, or a monthly plot without a time axis.
    """
    if kind not in KINDS:
        raise ValueError(f"Unknown plot kind {kind!r}; choose one of {', '.join(KINDS)}")
    if signal not in result.hourly:
        raise ValueError(f"No hourly signal {signal!r}; available: {', '.join(sorted(result.hourly))}")
    plt = _pyplot()
    values = np.asarray(result.hourly[signal], dtype=float)
    unit = result.units.get(signal, "")
    with plt.rc_context({}):
        if ax is None:
            figure, ax = plt.subplots(figsize=(8, 3.5), layout="constrained")
        else:
            figure = ax.figure
        if kind == "hourly":
            x = result.time_axis if result.time_axis is not None else np.arange(values.size)
            ax.plot(x, values, linewidth=0.6)
            ax.set_xlabel("Hour (local standard time)" if result.time_axis is not None else "Hour")
        else:
            if result.time_axis is None:
                raise ValueError("A monthly plot needs the result's time axis")
            months = np.asarray(result.time_axis, dtype="datetime64[M]")
            labels = np.unique(months)
            sums = [np.nansum(values[months == month]) for month in labels]
            ax.bar([str(month) for month in labels], sums)
            ax.set_xlabel("Month")
            ax.tick_params(axis="x", labelrotation=45)
        ax.set_ylabel(f"{signal} [{unit}]" if unit else signal)
        ax.set_title(f"{signal} ({kind})")
    return figure
