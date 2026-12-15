"""The staged-renovation walkthrough in docs runs as written."""

import re
from pathlib import Path

import pytest

data = pytest.importorskip("epsm_data")

PAGE = Path(__file__).resolve().parents[2] / "docs" / "staged-renovation.md"


@pytest.mark.skipif(not hasattr(data.RenovationCatalogue, "existing_equipment"),
                    reason="needs an epsm_data with existing-equipment products")
def test_staged_renovation_page_runs():
    blocks = re.findall(r"```python\n(.*?)```", PAGE.read_text(encoding="utf-8"), re.S)
    assert len(blocks) >= 6
    namespace = {}
    for block in blocks:
        exec(compile(block, str(PAGE), "exec"), namespace)
