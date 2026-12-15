Engines and results
===================

Every engine has ``check()`` and ``run()``. ``apply_delivery`` is the shared
FVP, heating-delivery and PV step every engine calls after its demand
calculation.

.. autofunction:: epsm_core.engine

.. autofunction:: epsm_core.available_engines

.. autoclass:: epsm_core.Engine

.. autoclass:: epsm_core.engines.EnergyPlusEngine
   :members: check, run

.. autoclass:: epsm_core.SimulationResult
   :members: table, to_dataframe, plot, export, to_dict, from_dict

.. autofunction:: epsm_core.apply_delivery

Readiness parity
----------------

.. automodule:: epsm_core.parity
   :members: readiness_gaps, parity_buildings, ReadinessException, ReadinessGap
