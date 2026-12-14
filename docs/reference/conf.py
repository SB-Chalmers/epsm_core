# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Sanjay Somanath
# License: MIT; see the project-root LICENSE for the full permission and warranty terms.

"""Build the installed epsm_core API reference from its NumPy-style docstrings."""

from epsm_core._version import __version__

project = "EPSM Core"
copyright = "2026, Sanjay Somanath"
release = __version__
extensions = ["sphinx.ext.autodoc", "sphinx.ext.napoleon", "sphinx.ext.doctest"]
napoleon_numpy_docstring = True
napoleon_google_docstring = False
autoclass_content = "class"
autodoc_typehints = "none"  # Types and units are explained in NumPy sections.
autodoc_member_order = "bysource"
root_doc = "index"
exclude_patterns = ["_build"]
html_theme = "alabaster"
