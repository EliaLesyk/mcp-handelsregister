import json
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def hrai_search_response() -> dict:
    return json.loads((FIXTURES_DIR / "hrai_search_response.json").read_text())


@pytest.fixture
def hrai_company_response() -> dict:
    return json.loads((FIXTURES_DIR / "hrai_company_response.json").read_text())
