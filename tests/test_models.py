import pytest
from pydantic import ValidationError

from mcp_handelsregister.models.company import (
    Address,
    AuszugSection,
    CompanyDetails,
    CompanySearchResult,
    HandelsregisterAuszug,
    Registration,
    ShareCapital,
)
from mcp_handelsregister.models.financials import (
    Bilanz,
    CompanyFinancials,
    FinancialLineItem,
    GuV,
    Jahresabschluss,
)
from mcp_handelsregister.models.officers import CompanyOfficers, Officer, Shareholder
from mcp_handelsregister.models.search import SearchFilters


class TestCompanySearchResult:
    def test_minimal(self):
        r = CompanySearchResult(entity_id="123", name="Test GmbH")
        assert r.entity_id == "123"
        assert r.name == "Test GmbH"
        assert r.legal_form is None
        assert r.data_source == ""

    def test_full(self):
        r = CompanySearchResult(
            entity_id="abc",
            name="BMW AG",
            legal_form="Aktiengesellschaft",
            registration_court="AG Muenchen",
            registration_number="42600",
            registration_type="HRB",
            city="Muenchen",
            postal_code="80809",
            status="aktiv",
            data_source="handelsregister.ai",
        )
        assert r.registration_type == "HRB"
        assert r.city == "Muenchen"


class TestCompanyDetails:
    def test_minimal(self):
        c = CompanyDetails(name="Test GmbH")
        assert c.name == "Test GmbH"
        assert c.current_officers == []
        assert c.retrieved_at  # auto-generated

    def test_with_nested(self):
        c = CompanyDetails(
            name="Muster GmbH",
            registration=Registration(court="AG Muenchen", number="123456", type="HRB"),
            address=Address(city="Muenchen", postal_code="80331"),
            share_capital=ShareCapital(amount="25000", type="Stammkapital"),
            current_officers=[Officer(name="Max", role="GF")],
        )
        assert c.registration.court == "AG Muenchen"
        assert c.address.city == "Muenchen"
        assert c.share_capital.amount == "25000"
        assert len(c.current_officers) == 1


class TestOfficer:
    def test_minimal(self):
        o = Officer(name="Max Mustermann", role="Geschaeftsfuehrer")
        assert o.is_current is True
        assert o.date_from is None

    def test_historical(self):
        o = Officer(
            name="Hans", role="GF", date_from="2020-01-01", date_to="2023-12-31", is_current=False
        )
        assert o.is_current is False
        assert o.date_to == "2023-12-31"


class TestShareholder:
    def test_with_percentage(self):
        s = Shareholder(name="Max", share_percentage=50.0)
        assert s.share_percentage == 50.0

    def test_with_amount(self):
        s = Shareholder(name="Holding GmbH", share_amount="12.500,00 EUR", share_type="Geschaeftsanteil")
        assert s.share_amount == "12.500,00 EUR"


class TestHandelsregisterAuszug:
    def test_with_sections(self):
        a = HandelsregisterAuszug(
            company_name="Test GmbH",
            auszug_text="test",
            sections=[
                AuszugSection(number="1", title="Firma", content="Test GmbH"),
                AuszugSection(number="2", title="Sitz", content="Muenchen"),
            ],
        )
        assert len(a.sections) == 2
        assert a.sections[0].title == "Firma"


class TestSearchFilters:
    def test_empty(self):
        f = SearchFilters()
        assert f.city is None

    def test_with_values(self):
        f = SearchFilters(city="Muenchen", register_type="HRB")
        assert f.city == "Muenchen"
        assert f.register_type == "HRB"


# --- Financial models ---


class TestFinancialLineItem:
    def test_minimal(self):
        item = FinancialLineItem(name="total", label="Bilanzsumme")
        assert item.value is None
        assert item.previous_value is None
        assert item.children == []

    def test_with_values_and_children(self):
        child = FinancialLineItem(name="sachanlagen", label="Sachanlagen", value=80000.0)
        parent = FinancialLineItem(
            name="anlagevermoegen",
            label="Anlagevermoegen",
            value=125000.0,
            previous_value=110000.0,
            children=[child],
        )
        assert parent.value == 125000.0
        assert parent.previous_value == 110000.0
        assert len(parent.children) == 1
        assert parent.children[0].name == "sachanlagen"


class TestJahresabschluss:
    def test_minimal(self):
        ja = Jahresabschluss(fiscal_year_end="2023-12-31")
        assert ja.consolidated is False
        assert ja.bilanz is None
        assert ja.guv is None

    def test_full(self):
        bilanz = Bilanz(
            aktiva=[FinancialLineItem(name="aktiva_total", label="Aktiva", value=500000.0)],
            passiva=[FinancialLineItem(name="passiva_total", label="Passiva", value=500000.0)],
        )
        guv = GuV(items=[FinancialLineItem(name="umsatz", label="Umsatzerloese", value=1000000.0)])
        ja = Jahresabschluss(
            report_id="r1",
            fiscal_year_start="2023-01-01",
            fiscal_year_end="2023-12-31",
            consolidated=True,
            bilanz=bilanz,
            guv=guv,
        )
        assert ja.bilanz.aktiva[0].value == 500000.0
        assert ja.guv.items[0].value == 1000000.0
        assert ja.consolidated is True


class TestCompanyFinancials:
    def test_with_reports(self):
        cf = CompanyFinancials(
            company_name="Test GmbH",
            reports=[
                Jahresabschluss(fiscal_year_end="2023-12-31"),
                Jahresabschluss(fiscal_year_end="2022-12-31"),
            ],
            available_years=["2023", "2022"],
            data_source="OpenRegister.de",
        )
        assert len(cf.reports) == 2
        assert cf.available_years == ["2023", "2022"]
        assert cf.retrieved_at  # auto-generated

    def test_empty(self):
        cf = CompanyFinancials(company_name="Leer GmbH")
        assert cf.reports == []
        assert cf.available_years == []
