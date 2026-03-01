"""Tests for the 3-tier data source registry."""

from unittest.mock import AsyncMock

import httpx
import pytest

from mcp_handelsregister.clients.bundesapi_client import BundesAPIClient
from mcp_handelsregister.clients.hrai_client import HRAIClient
from mcp_handelsregister.clients.openregister_client import OpenRegisterClient
from mcp_handelsregister.clients.registry import DataSourceRegistry
from mcp_handelsregister.models.company import CompanyDetails, CompanySearchResult, Registration
from mcp_handelsregister.models.financials import CompanyFinancials, Jahresabschluss
from mcp_handelsregister.models.officers import CompanyOfficers, Officer, Shareholder
from mcp_handelsregister.utils.errors import (
    AuthenticationError,
    DataSourceUnavailableError,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_free():
    client = AsyncMock(spec=BundesAPIClient)
    client.is_available.return_value = True
    return client


@pytest.fixture
def mock_enriched():
    client = AsyncMock(spec=OpenRegisterClient)
    client.is_available.return_value = True
    return client


@pytest.fixture
def mock_paid():
    client = AsyncMock(spec=HRAIClient)
    client.is_available.return_value = True
    return client


@pytest.fixture
def free_search_results():
    return [
        CompanySearchResult(entity_id="1", name="Test GmbH", data_source="bundesAPI"),
    ]


@pytest.fixture
def enriched_search_results():
    return [
        CompanySearchResult(entity_id="DE-HRB-M1101-1", name="Test GmbH", data_source="OpenRegister.de"),
    ]


@pytest.fixture
def paid_search_results():
    return [
        CompanySearchResult(entity_id="1", name="Test GmbH", data_source="handelsregister.ai"),
    ]


@pytest.fixture
def sparse_company():
    """Company from bundesAPI: has name + registration but no officers, no purpose."""
    return CompanyDetails(
        entity_id="1",
        name="Test GmbH",
        registration=Registration(court="AG Muenchen", number="12345", type="HRB"),
        data_source="bundesAPI",
    )


@pytest.fixture
def enriched_company():
    """Company from OpenRegister: has officers, purpose, capital."""
    return CompanyDetails(
        entity_id="DE-HRB-M1101-1",
        name="Test GmbH",
        purpose="Softwareentwicklung",
        current_officers=[Officer(name="Max Mustermann", role="Geschaeftsfuehrer")],
        data_source="OpenRegister.de",
    )


@pytest.fixture
def rich_company():
    """Company from HRAI: has officers, purpose, capital."""
    return CompanyDetails(
        entity_id="1",
        name="Test GmbH",
        purpose="Softwareentwicklung",
        current_officers=[Officer(name="Max Mustermann", role="Geschaeftsfuehrer")],
        data_source="handelsregister.ai",
    )


@pytest.fixture
def empty_officers():
    """Officers from bundesAPI: always empty."""
    return CompanyOfficers(
        company_name="Test GmbH",
        current_officers=[],
        data_source="bundesAPI",
    )


@pytest.fixture
def enriched_officers():
    """Officers from OpenRegister: has Gesellschafter!"""
    return CompanyOfficers(
        company_name="Test GmbH",
        current_officers=[Officer(name="Max Mustermann", role="Geschaeftsfuehrer")],
        shareholders=[
            Shareholder(name="Anna Schmidt", share_amount="12500", share_percentage=50.0),
        ],
        data_source="OpenRegister.de",
    )


@pytest.fixture
def full_officers():
    """Officers from HRAI: has data."""
    return CompanyOfficers(
        company_name="Test GmbH",
        current_officers=[Officer(name="Max Mustermann", role="Geschaeftsfuehrer")],
        data_source="handelsregister.ai",
    )


# ---------------------------------------------------------------------------
# Search: free → enriched → paid
# ---------------------------------------------------------------------------

class TestSearchRouting:
    """Search uses free source first (unlimited), then enriched, then paid."""

    async def test_search_uses_free_first(self, mock_free, mock_enriched, mock_paid, free_search_results):
        mock_free.search.return_value = free_search_results
        registry = DataSourceRegistry(free=mock_free, enriched=mock_enriched, paid=mock_paid)

        results = await registry.search("Test")
        assert results[0].data_source == "bundesAPI"
        mock_free.search.assert_called_once()
        mock_enriched.search.assert_not_called()
        mock_paid.search.assert_not_called()

    async def test_search_falls_to_enriched_when_free_empty(
        self, mock_free, mock_enriched, mock_paid, enriched_search_results
    ):
        mock_free.search.return_value = []
        mock_enriched.search.return_value = enriched_search_results
        registry = DataSourceRegistry(free=mock_free, enriched=mock_enriched, paid=mock_paid)

        results = await registry.search("Test")
        assert results[0].data_source == "OpenRegister.de"
        mock_free.search.assert_called_once()
        mock_enriched.search.assert_called_once()
        mock_paid.search.assert_not_called()

    async def test_search_falls_to_paid_when_enriched_also_empty(
        self, mock_free, mock_enriched, mock_paid, paid_search_results
    ):
        mock_free.search.return_value = []
        mock_enriched.search.return_value = []
        mock_paid.search.return_value = paid_search_results
        registry = DataSourceRegistry(free=mock_free, enriched=mock_enriched, paid=mock_paid)

        results = await registry.search("Test")
        assert results[0].data_source == "handelsregister.ai"

    async def test_search_works_without_enriched_or_paid(self, mock_free, free_search_results):
        mock_free.search.return_value = free_search_results
        registry = DataSourceRegistry(free=mock_free)

        results = await registry.search("Test")
        assert results[0].data_source == "bundesAPI"


# ---------------------------------------------------------------------------
# Company Details: enriched → paid → free
# ---------------------------------------------------------------------------

class TestCompanyRouting:
    """Company details uses enriched first (richer data), then paid, then free."""

    async def test_company_uses_enriched_first(
        self, mock_free, mock_enriched, mock_paid, enriched_company
    ):
        mock_enriched.get_company.return_value = enriched_company
        registry = DataSourceRegistry(free=mock_free, enriched=mock_enriched, paid=mock_paid)

        result = await registry.get_company(query="Test")
        assert result.data_source == "OpenRegister.de"
        mock_enriched.get_company.assert_called_once()
        mock_paid.get_company.assert_not_called()
        mock_free.get_company.assert_not_called()

    async def test_company_falls_to_paid_when_enriched_sparse(
        self, mock_free, mock_enriched, mock_paid, sparse_company, rich_company
    ):
        mock_enriched.get_company.return_value = sparse_company  # no officers/purpose
        mock_paid.get_company.return_value = rich_company
        registry = DataSourceRegistry(free=mock_free, enriched=mock_enriched, paid=mock_paid)

        result = await registry.get_company(query="Test")
        assert result.data_source == "handelsregister.ai"

    async def test_company_falls_to_free_when_enriched_fails(
        self, mock_free, mock_enriched, sparse_company
    ):
        mock_enriched.get_company.side_effect = Exception("API error")
        mock_free.get_company.return_value = sparse_company
        registry = DataSourceRegistry(free=mock_free, enriched=mock_enriched)

        result = await registry.get_company(query="Test")
        assert result.data_source == "bundesAPI"

    async def test_company_returns_sparse_when_only_free(self, mock_free, sparse_company):
        mock_free.get_company.return_value = sparse_company
        registry = DataSourceRegistry(free=mock_free)

        result = await registry.get_company(query="Test")
        assert result.data_source == "bundesAPI"


# ---------------------------------------------------------------------------
# Officers: enriched → paid → free  (Gesellschafter!)
# ---------------------------------------------------------------------------

class TestOfficersRouting:
    """Officers uses enriched first — OpenRegister provides Gesellschafter data!"""

    async def test_officers_uses_enriched_first(
        self, mock_free, mock_enriched, mock_paid, enriched_officers
    ):
        mock_enriched.get_officers.return_value = enriched_officers
        registry = DataSourceRegistry(free=mock_free, enriched=mock_enriched, paid=mock_paid)

        result = await registry.get_officers(query="Test")
        assert result.data_source == "OpenRegister.de"
        assert len(result.current_officers) == 1
        assert len(result.shareholders) == 1
        mock_enriched.get_officers.assert_called_once()
        mock_paid.get_officers.assert_not_called()

    async def test_officers_falls_to_paid_when_enriched_empty(
        self, mock_free, mock_enriched, mock_paid, empty_officers, full_officers
    ):
        mock_enriched.get_officers.return_value = empty_officers
        mock_paid.get_officers.return_value = full_officers
        registry = DataSourceRegistry(free=mock_free, enriched=mock_enriched, paid=mock_paid)

        result = await registry.get_officers(query="Test")
        assert result.data_source == "handelsregister.ai"

    async def test_officers_returns_empty_when_only_free(self, mock_free, empty_officers):
        mock_free.get_officers.return_value = empty_officers
        registry = DataSourceRegistry(free=mock_free)

        result = await registry.get_officers(query="Test")
        assert result.data_source == "bundesAPI"
        assert len(result.current_officers) == 0

    async def test_officers_skips_enriched_when_no_key(
        self, mock_free, mock_paid, empty_officers, full_officers
    ):
        """No enriched source configured -> skip to paid."""
        mock_free.get_officers.return_value = empty_officers
        mock_paid.get_officers.return_value = full_officers
        registry = DataSourceRegistry(free=mock_free, enriched=None, paid=mock_paid)

        result = await registry.get_officers(query="Test")
        assert result.data_source == "handelsregister.ai"


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------

class TestErrorHandling:
    async def test_raises_when_all_fail(self, mock_free, mock_enriched, mock_paid):
        mock_free.search.side_effect = Exception("Free failed")
        mock_enriched.search.side_effect = Exception("Enriched failed")
        mock_paid.search.return_value = []
        registry = DataSourceRegistry(free=mock_free, enriched=mock_enriched, paid=mock_paid)

        results = await registry.search("Test")
        assert results == []

    async def test_raises_when_no_source_configured(self):
        registry = DataSourceRegistry()

        with pytest.raises(DataSourceUnavailableError):
            await registry.search("Test")

    async def test_raises_when_free_fails_and_no_others(self, mock_free):
        mock_free.search.side_effect = Exception("Free failed")
        registry = DataSourceRegistry(free=mock_free)

        with pytest.raises(DataSourceUnavailableError):
            await registry.search("Test")

    async def test_auth_error_skips_to_next(self, mock_enriched, mock_free, sparse_company):
        """Auth error on enriched -> try free."""
        mock_enriched.get_company.side_effect = AuthenticationError()
        mock_free.get_company.return_value = sparse_company
        registry = DataSourceRegistry(free=mock_free, enriched=mock_enriched)

        result = await registry.get_company(query="Test")
        assert result.data_source == "bundesAPI"

    async def test_http_error_skips_to_next(self, mock_enriched, mock_paid, rich_company):
        """HTTP error on enriched -> try paid."""
        mock_enriched.get_company.side_effect = httpx.ConnectError("Connection failed")
        mock_paid.get_company.return_value = rich_company
        registry = DataSourceRegistry(enriched=mock_enriched, paid=mock_paid)

        result = await registry.get_company(query="Test")
        assert result.data_source == "handelsregister.ai"


# ---------------------------------------------------------------------------
# Financials: enriched → paid  (no free source for financials)
# ---------------------------------------------------------------------------

class TestFinancialsRouting:
    """Financials uses enriched (OpenRegister) first, then paid. No free source."""

    @pytest.fixture
    def enriched_financials(self):
        return CompanyFinancials(
            company_name="Test GmbH",
            reports=[Jahresabschluss(fiscal_year_end="2023-12-31")],
            available_years=["2023"],
            data_source="OpenRegister.de",
        )

    @pytest.fixture
    def paid_financials(self):
        return CompanyFinancials(
            company_name="Test GmbH",
            reports=[Jahresabschluss(fiscal_year_end="2023-12-31")],
            available_years=["2023"],
            data_source="handelsregister.ai",
        )

    @pytest.fixture
    def empty_financials(self):
        return CompanyFinancials(
            company_name="Test GmbH",
            reports=[],
            data_source="OpenRegister.de",
        )

    async def test_financials_uses_enriched_first(
        self, mock_enriched, mock_paid, enriched_financials
    ):
        mock_enriched.get_financials.return_value = enriched_financials
        registry = DataSourceRegistry(enriched=mock_enriched, paid=mock_paid)

        result = await registry.get_financials(query="Test")
        assert result.data_source == "OpenRegister.de"
        mock_enriched.get_financials.assert_called_once()
        mock_paid.get_financials.assert_not_called()

    async def test_financials_falls_to_paid_when_enriched_empty(
        self, mock_enriched, mock_paid, empty_financials, paid_financials
    ):
        mock_enriched.get_financials.return_value = empty_financials
        mock_paid.get_financials.return_value = paid_financials
        registry = DataSourceRegistry(enriched=mock_enriched, paid=mock_paid)

        result = await registry.get_financials(query="Test")
        assert result.data_source == "handelsregister.ai"

    async def test_financials_falls_to_paid_when_enriched_fails(
        self, mock_enriched, mock_paid, paid_financials
    ):
        mock_enriched.get_financials.side_effect = Exception("API error")
        mock_paid.get_financials.return_value = paid_financials
        registry = DataSourceRegistry(enriched=mock_enriched, paid=mock_paid)

        result = await registry.get_financials(query="Test")
        assert result.data_source == "handelsregister.ai"

    async def test_financials_raises_when_no_source(self, mock_free):
        """Only free source configured — should fail since bundesAPI has no financials."""
        registry = DataSourceRegistry(free=mock_free)

        with pytest.raises(DataSourceUnavailableError):
            await registry.get_financials(query="Test")
