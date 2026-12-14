EPSM Core API reference
=======================

EPSM Core holds the physical building model: geometry, constructions, operation
and systems. It runs buildings through one engine interface (EnergyPlus ships
with Core; epsm_rc registers itself) and reports material quantities for
assessment. Weather is supplied to each run.

Start with the guides in the repository's ``docs`` folder, for example the
physical building guide and the simulation engines page. Use this reference
when you need the details of an object or operation.

.. toctree::
   :maxdepth: 2

   building
   engines
   renovation
   formats
