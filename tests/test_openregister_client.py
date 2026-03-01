"""Tests for the OpenRegister.de API client."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from mcp_handelsregister.clients.openregister_client import OpenRegisterClient
from mcp_handelsregister.utils.errors import CompanyNotFoundError


# ---------------------------------------------------------------------------
# Helpers: mock SDK response objects
# ---------------------------------------------------------------------------

def _make_search_result(**overrides):
    """Create a mock search result matching openregister SDK CompanySearch.Result."""
    defaults = {
        "company_id": "DE-HRB-M1101-123456",
        "name": "Test GmbH",
        "active": True,
        "legal_form": "gmbh",
        "register_court": "Amtsgericht München",
        "register_number": "123456",
        "register_type": "HRB",
        "country": "DE",
    }
    defaults.update(overrides)
    obj = MagicMock()
    for k, v in defaults.items():
        setattr(obj, k, v)
    return obj


def _make_search_response(results):
    resp = MagicMock()
    resp.results = results
    resp.pagination = MagicMock(total_results=len(results))
    return resp


def _make_natural_person(first_name="Max", last_name="Müller", city="München", date_of_birth=None):
    p = MagicMock()
    p.first_name = first_name
    p.last_name = last_name
    p.city = city
    p.date_of_birth = date_of_birth
    return p


def _make_legal_person(name="Holding GmbH", city="Berlin", country="DE"):
    p = MagicMock()
    p.name = name
    p.city = city
    p.country = country
    return p


def _make_representation(name="Max Müller", role="DIRECTOR", start_date="2020-01-01", end_date=None, natural_person=None):
    rep = MagicMock()
    rep.name = name
    rep.role = role
    rep.start_date = start_date
    rep.end_date = end_date
    rep.type = "natural_person"
    rep.natural_person = natural_person or _make_natural_person()
    rep.legal_person = None
    return rep


def _make_owner(name="Anna Schmidt", nominal_share=12500.0, percentage_share=50.0, relation_type="shareholder", owner_type="natural_person"):
    owner = MagicMock()
    owner.name = name
    owner.id = "uuid-123"
    owner.nominal_share = nominal_share
    owner.percentage_share = percentage_share
    owner.relation_type = relation_type
    owner.type = owner_type
    owner.start = "2019-05-15"
    owner.natural_person = _make_natural_person(first_name="Anna", last_name="Schmidt") if owner_type == "natural_person" else None
    owner.legal_person = _make_legal_person() if owner_type == "legal_person" else None
    return owner


def _make_company_details(name="Test GmbH", representations=None, capital_amount=25000.0):
    data = MagicMock()
    data.id = "DE-HRB-M1101-123456"
    data.name = MagicMock(name_attribute="name")
    data.name.name = name
    data.status = "active"
    data.legal_form = "gmbh"

    data.register = MagicMock()
    data.register.register_court = "Amtsgericht München"
    data.register.register_number = "123456"
    data.register.register_type = "HRB"

    data.address = MagicMock()
    data.address.street = "Musterstraße 1"
    data.address.postal_code = "80333"
    data.address.city = "München"
    data.address.formatted_value = "Musterstraße 1, 80333 München"

    data.capital = MagicMock()
    data.capital.amount = capital_amount
    data.capital.currency = "EUR"

    data.purpose = MagicMock()
    data.purpose.purpose = "Softwareentwicklung und IT-Beratung"

    data.representation = representations or [_make_representation()]
    data.sources = []
    return data


def _make_owners_response(owners=None):
    resp = MagicMock()
    resp.company_id = "DE-HRB-M1101-123456"
    resp.owners = owners or [
        _make_owner("Anna Schmidt", 12500.0, 50.0, "shareholder", "natural_person"),
        _make_owner("Holding GmbH", 12500.0, 50.0, "shareholder", "legal_person"),
    ]
    resp.sources = [MagicMock(document_url="https://example.com/signed-pdf")]
    return resp


# ---------------------------------------------------------------------------
# Tests: Availability
# ---------------------------------------------------------------------------

class TestAvailability:
    def test_available_with_key(self):
        client = OpenRegisterClient(api_key="test_key")
        assert client.is_available() is True

    def test_not_available_without_key(self):
        client = OpenRegisterClient(api_key="")
        assert client.is_available() is False


# ---------------------------------------------------------------------------
# Tests: Search
# ---------------------------------------------------------------------------

class TestSearch:
    @pytest.fixture
    def client(self):
        return OpenRegisterClient(api_key="test_key")

    async def test_search_success(self, client):
        mock_resp = _make_search_response([
            _make_search_result(company_id="DE-HRB-M1101-111", name="Alpha GmbH"),
            _make_search_result(company_id="DE-HRB-B1101-222", name="Beta GmbH", register_court="Amtsgericht Berlin"),
        ])
        client._client.search.find_companies_v1 = AsyncMock(return_value=mock_resp)

        results = await client.search("test", max_results=10)
        assert len(results) == 2
        assert results[0].name == "Alpha GmbH"
        assert results[0].entity_id == "DE-HRB-M1101-111"
        assert results[0].data_source == "OpenRegister.de"
        assert results[1].name == "Beta GmbH"

    async def test_search_empty(self, client):
        mock_resp = _make_search_response([])
        client._client.search.find_companies_v1 = AsyncMock(return_value=mock_resp)

        results = await client.search("nonexistent")
        assert results == []

    async def test_search_with_filter(self, client):
        """Filters are applied locally after API call."""
        from mcp_handelsregister.models.search import SearchFilters

        mock_resp = _make_search_response([
            _make_search_result(register_type="HRB"),
            _make_search_result(register_type="HRA", name="KG Firma"),
        ])
        client._client.search.find_companies_v1 = AsyncMock(return_value=mock_resp)

        results = await client.search("test", filters=SearchFilters(register_type="HRB"))
        assert len(results) == 1
        assert results[0].registration_type == "HRB"


# ---------------------------------------------------------------------------
# Tests: Company Details
# ---------------------------------------------------------------------------

class TestGetCompany:
    @pytest.fixture
    def client(self):
        return OpenRegisterClient(api_key="test_key")

    async def test_get_company_with_management(self, client):
        details = _make_company_details(
            name="Muster GmbH",
            representations=[
                _make_representation("Hans Chef", "DIRECTOR", "2020-01-01"),
                _make_representation("Lisa Prokura", "PROKURA", "2021-06-15"),
            ],
        )

        # Mock search + details
        search_resp = _make_search_response([_make_search_result()])
        client._client.search.find_companies_v1 = AsyncMock(return_value=search_resp)
        client._client.company.get_details_v1 = AsyncMock(return_value=details)

        company = await client.get_company(query="Muster GmbH")

        assert company.name == "Muster GmbH"
        assert company.purpose == "Softwareentwicklung und IT-Beratung"
        assert company.share_capital.amount == "25000.0"
        assert company.share_capital.currency == "EUR"
        assert len(company.current_officers) == 2
        assert company.current_officers[0].name == "Hans Chef"
        assert company.current_officers[0].role == "Geschäftsführer"
        assert company.current_officers[1].role == "Prokurist"
        assert company.data_source == "OpenRegister.de"

    async def test_get_company_by_openregister_id(self, client):
        """When entity_id starts with DE-, skip search and call details directly."""
        details = _make_company_details()
        client._client.company.get_details_v1 = AsyncMock(return_value=details)

        company = await client.get_company(entity_id="DE-HRB-M1101-123456")
        assert company.entity_id == "DE-HRB-M1101-123456"
        # Should NOT have called search
        assert not hasattr(client._client.search.find_companies_v1, "call_count") or \
               client._client.search.find_companies_v1.call_count == 0


# ---------------------------------------------------------------------------
# Tests: Officers & Shareholders (Gesellschafter)
# ---------------------------------------------------------------------------

class TestGetOfficers:
    @pytest.fixture
    def client(self):
        return OpenRegisterClient(api_key="test_key")

    async def test_get_officers_with_shareholders(self, client):
        """Core test: Gesellschafter data with share amounts and percentages."""
        details = _make_company_details(
            representations=[
                _make_representation("Hans Chef", "DIRECTOR"),
            ],
        )
        owners = _make_owners_response([
            _make_owner("Anna Schmidt", 12500.0, 50.0, "shareholder", "natural_person"),
            _make_owner("Holding GmbH", 12500.0, 50.0, "shareholder", "legal_person"),
        ])

        search_resp = _make_search_response([_make_search_result()])
        client._client.search.find_companies_v1 = AsyncMock(return_value=search_resp)
        client._client.company.get_details_v1 = AsyncMock(return_value=details)
        client._client.company.get_owners_v1 = AsyncMock(return_value=owners)

        officers = await client.get_officers(query="Test GmbH")

        assert officers.company_name == "Test GmbH"
        assert len(officers.current_officers) == 1
        assert officers.current_officers[0].name == "Hans Chef"
        assert officers.current_officers[0].role == "Geschäftsführer"

        assert len(officers.shareholders) == 2
        assert officers.shareholders[0].name == "Anna Schmidt"
        assert officers.shareholders[0].share_amount == "12500.0"
        assert officers.shareholders[0].share_percentage == 50.0
        assert officers.shareholders[0].shareholder_type == "natürliche Person"

        assert officers.shareholders[1].name == "Holding GmbH"
        assert officers.shareholders[1].shareholder_type == "juristische Person"

    async def test_officers_without_shareholders(self, client):
        """When include_shareholders=False, skip owners endpoint."""
        details = _make_company_details()
        search_resp = _make_search_response([_make_search_result()])
        client._client.search.find_companies_v1 = AsyncMock(return_value=search_resp)
        client._client.company.get_details_v1 = AsyncMock(return_value=details)

        officers = await client.get_officers(query="Test", include_shareholders=False)
        assert officers.shareholders == []

    async def test_officers_with_historical(self, client):
        """Include past officers when requested."""
        reps = [
            _make_representation("Current CEO", "DIRECTOR", "2020-01-01", end_date=None),
            _make_representation("Old CEO", "DIRECTOR", "2010-01-01", end_date="2019-12-31"),
        ]
        details = _make_company_details(representations=reps)
        owners = _make_owners_response([])

        search_resp = _make_search_response([_make_search_result()])
        client._client.search.find_companies_v1 = AsyncMock(return_value=search_resp)
        client._client.company.get_details_v1 = AsyncMock(return_value=details)
        client._client.company.get_owners_v1 = AsyncMock(return_value=owners)

        officers = await client.get_officers(query="Test", include_historical=True)
        assert len(officers.current_officers) == 1
        assert officers.current_officers[0].name == "Current CEO"
        assert len(officers.past_officers) == 1
        assert officers.past_officers[0].name == "Old CEO"
        assert officers.past_officers[0].is_current is False

    async def test_owners_endpoint_failure_graceful(self, client):
        """If owners endpoint fails, still return officers from representation[]."""
        details = _make_company_details()
        search_resp = _make_search_response([_make_search_result()])
        client._client.search.find_companies_v1 = AsyncMock(return_value=search_resp)
        client._client.company.get_details_v1 = AsyncMock(return_value=details)
        client._client.company.get_owners_v1 = AsyncMock(side_effect=Exception("Not supported"))

        officers = await client.get_officers(query="Test")
        assert len(officers.current_officers) == 1  # from representation
        assert officers.shareholders == []  # owners failed gracefully


# ---------------------------------------------------------------------------
# Tests: Auszug
# ---------------------------------------------------------------------------

class TestGetAuszug:
    @pytest.fixture
    def client(self):
        return OpenRegisterClient(api_key="test_key")

    async def test_get_auszug_structured(self, client):
        details = _make_company_details(
            name="Auszug GmbH",
            representations=[_make_representation("CEO Max", "DIRECTOR")],
        )
        search_resp = _make_search_response([_make_search_result()])
        client._client.search.find_companies_v1 = AsyncMock(return_value=search_resp)
        client._client.company.get_details_v1 = AsyncMock(return_value=details)

        auszug = await client.get_auszug(query="Auszug GmbH")

        assert auszug.company_name == "Auszug GmbH"
        assert auszug.data_source == "OpenRegister.de"
        assert len(auszug.sections) >= 5  # Firma, Register, GF, Adresse, Gegenstand, Kapital, Rechtsform
        assert "HANDELSREGISTERAUSZUG" in auszug.auszug_text
        assert "CEO Max" in auszug.auszug_text


# ---------------------------------------------------------------------------
# Tests: ID Resolution
# ---------------------------------------------------------------------------

class TestResolveCompanyId:
    @pytest.fixture
    def client(self):
        return OpenRegisterClient(api_key="test_key")

    async def test_direct_openregister_id(self, client):
        """DE-prefixed IDs are used directly without search."""
        result = await client._resolve_company_id(entity_id="DE-HRB-M1101-123456")
        assert result == "DE-HRB-M1101-123456"

    async def test_search_by_query(self, client):
        search_resp = _make_search_response([
            _make_search_result(company_id="DE-HRB-M1101-999"),
        ])
        client._client.search.find_companies_v1 = AsyncMock(return_value=search_resp)

        result = await client._resolve_company_id(query="Some Company")
        assert result == "DE-HRB-M1101-999"

    async def test_not_found_raises(self, client):
        search_resp = _make_search_response([])
        client._client.search.find_companies_v1 = AsyncMock(return_value=search_resp)

        with pytest.raises(CompanyNotFoundError):
            await client._resolve_company_id(query="nonexistent")


# ---------------------------------------------------------------------------
# Helpers: mock SDK financial response objects
# ---------------------------------------------------------------------------

def _make_report_row(name="Anlagevermoegen", formatted_name="Anlagevermoegen",
                     current_value=12500000, previous_value=11000000, children=None):
    row = MagicMock()
    row.name = name
    row.formatted_name = formatted_name
    row.current_value = current_value
    row.previous_value = previous_value
    row.children = children or []
    return row


def _make_report_table(rows=None):
    table = MagicMock()
    table.rows = rows or []
    return table


def _make_financial_report(report_id="r1", end_date="2023-12-31", start_date="2023-01-01",
                           consolidated=False, aktiva_rows=None, passiva_rows=None, guv_rows=None):
    report = MagicMock()
    report.report_id = report_id
    report.report_end_date = end_date
    report.report_start_date = start_date
    report.consolidated = consolidated
    report.aktiva = _make_report_table(aktiva_rows or [_make_report_row()])
    report.passiva = _make_report_table(passiva_rows or [
        _make_report_row("Eigenkapital", "Eigenkapital", 5000000, 4500000),
    ])
    report.guv = _make_report_table(guv_rows) if guv_rows else None
    return report


def _make_financials_response(reports=None):
    resp = MagicMock()
    resp.reports = reports if reports is not None else [_make_financial_report()]
    resp.merged = None
    return resp


# ---------------------------------------------------------------------------
# Tests: Financials (Jahresabschluesse)
# ---------------------------------------------------------------------------

class TestGetFinancials:
    @pytest.fixture
    def client(self):
        return OpenRegisterClient(api_key="test_key")

    async def test_get_financials_success(self, client):
        financials_resp = _make_financials_response([
            _make_financial_report("r1", "2023-12-31", "2023-01-01"),
            _make_financial_report("r2", "2022-12-31", "2022-01-01"),
        ])
        details = _make_company_details(name="Finanz GmbH")
        search_resp = _make_search_response([_make_search_result()])

        client._client.search.find_companies_v1 = AsyncMock(return_value=search_resp)
        client._client.company.get_financials_v1 = AsyncMock(return_value=financials_resp)
        client._client.company.get_details_v1 = AsyncMock(return_value=details)

        result = await client.get_financials(query="Finanz GmbH")

        assert result.company_name == "Finanz GmbH"
        assert len(result.reports) == 2
        assert result.available_years == ["2023", "2022"]
        assert result.data_source == "OpenRegister.de"
        # Verify cent-to-EUR conversion (12500000 cents -> 125000.0 EUR)
        assert result.reports[0].bilanz.aktiva[0].value == 125000.0
        assert result.reports[0].bilanz.aktiva[0].previous_value == 110000.0
        # Passiva
        assert result.reports[0].bilanz.passiva[0].value == 50000.0

    async def test_get_financials_with_year_filter(self, client):
        financials_resp = _make_financials_response([
            _make_financial_report("r1", "2023-12-31"),
            _make_financial_report("r2", "2022-12-31"),
        ])
        details = _make_company_details()
        search_resp = _make_search_response([_make_search_result()])

        client._client.search.find_companies_v1 = AsyncMock(return_value=search_resp)
        client._client.company.get_financials_v1 = AsyncMock(return_value=financials_resp)
        client._client.company.get_details_v1 = AsyncMock(return_value=details)

        result = await client.get_financials(query="Test", year=2023)
        assert len(result.reports) == 1
        assert result.reports[0].fiscal_year_end == "2023-12-31"

    async def test_get_financials_empty(self, client):
        financials_resp = _make_financials_response([])
        details = _make_company_details()
        search_resp = _make_search_response([_make_search_result()])

        client._client.search.find_companies_v1 = AsyncMock(return_value=search_resp)
        client._client.company.get_financials_v1 = AsyncMock(return_value=financials_resp)
        client._client.company.get_details_v1 = AsyncMock(return_value=details)

        result = await client.get_financials(query="Test")
        assert result.reports == []
        assert result.available_years == []

    async def test_get_financials_with_guv(self, client):
        guv_rows = [_make_report_row("umsatz", "Umsatzerloese", 100000000, 90000000)]
        financials_resp = _make_financials_response([
            _make_financial_report(guv_rows=guv_rows),
        ])
        details = _make_company_details()
        search_resp = _make_search_response([_make_search_result()])

        client._client.search.find_companies_v1 = AsyncMock(return_value=search_resp)
        client._client.company.get_financials_v1 = AsyncMock(return_value=financials_resp)
        client._client.company.get_details_v1 = AsyncMock(return_value=details)

        result = await client.get_financials(query="Test")
        assert result.reports[0].guv is not None
        assert result.reports[0].guv.items[0].value == 1000000.0  # 100000000 cents -> EUR
        assert result.reports[0].guv.items[0].label == "Umsatzerloese"

    async def test_get_financials_with_nested_children(self, client):
        child = _make_report_row("sachanlagen", "Sachanlagen", 8000000, 7000000)
        parent = _make_report_row("anlagevermoegen", "Anlagevermoegen", 12500000, 11000000, children=[child])
        financials_resp = _make_financials_response([
            _make_financial_report(aktiva_rows=[parent]),
        ])
        details = _make_company_details()
        search_resp = _make_search_response([_make_search_result()])

        client._client.search.find_companies_v1 = AsyncMock(return_value=search_resp)
        client._client.company.get_financials_v1 = AsyncMock(return_value=financials_resp)
        client._client.company.get_details_v1 = AsyncMock(return_value=details)

        result = await client.get_financials(query="Test")
        aktiva = result.reports[0].bilanz.aktiva
        assert len(aktiva) == 1
        assert aktiva[0].label == "Anlagevermoegen"
        assert len(aktiva[0].children) == 1
        assert aktiva[0].children[0].label == "Sachanlagen"
        assert aktiva[0].children[0].value == 80000.0
