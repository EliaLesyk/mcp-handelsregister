import pytest
import httpx
import respx

from mcp_handelsregister.clients.hrai_client import HRAIClient
from mcp_handelsregister.utils.errors import AuthenticationError, CreditExhaustedError


@pytest.fixture
def client():
    return HRAIClient(api_key="test_key", timeout=10)


class TestHRAISearch:
    @respx.mock
    @pytest.mark.asyncio
    async def test_search_success(self, client, hrai_search_response):
        respx.get("https://handelsregister.ai/api/v1/search-organizations").mock(
            return_value=httpx.Response(200, json=hrai_search_response)
        )
        results = await client.search("Muster")
        assert len(results) == 2
        assert results[0].name == "Muster GmbH"
        assert results[0].entity_id == "abc123"
        assert results[0].data_source == "handelsregister.ai"
        assert results[0].city == "Muenchen"

    @respx.mock
    @pytest.mark.asyncio
    async def test_search_empty(self, client):
        respx.get("https://handelsregister.ai/api/v1/search-organizations").mock(
            return_value=httpx.Response(200, json={"results": []})
        )
        results = await client.search("xyznonexistent")
        assert results == []

    @respx.mock
    @pytest.mark.asyncio
    async def test_search_auth_error(self, client):
        respx.get("https://handelsregister.ai/api/v1/search-organizations").mock(
            return_value=httpx.Response(401)
        )
        with pytest.raises(AuthenticationError):
            await client.search("test")

    @respx.mock
    @pytest.mark.asyncio
    async def test_search_credit_exhausted(self, client):
        respx.get("https://handelsregister.ai/api/v1/search-organizations").mock(
            return_value=httpx.Response(402)
        )
        with pytest.raises(CreditExhaustedError):
            await client.search("test")


class TestHRAIGetCompany:
    @respx.mock
    @pytest.mark.asyncio
    async def test_get_company_success(self, client, hrai_company_response):
        respx.get("https://handelsregister.ai/api/v1/fetch-organization").mock(
            return_value=httpx.Response(200, json=hrai_company_response)
        )
        company = await client.get_company(entity_id="abc123")
        assert company.name == "Muster GmbH"
        assert company.legal_form == "Gesellschaft mit beschraenkter Haftung"
        assert company.is_active is True
        assert company.purpose == "Entwicklung und Vertrieb von Software"
        assert company.registration.court == "Amtsgericht Muenchen"
        assert company.registration.number == "123456"
        assert company.share_capital.amount == "25000.00"
        assert len(company.current_officers) == 2
        assert company.current_officers[0].name == "Max Mustermann"


class TestHRAIGetOfficers:
    @respx.mock
    @pytest.mark.asyncio
    async def test_get_officers_current_only(self, client, hrai_company_response):
        respx.get("https://handelsregister.ai/api/v1/fetch-organization").mock(
            return_value=httpx.Response(200, json=hrai_company_response)
        )
        officers = await client.get_officers(entity_id="abc123", include_historical=False)
        assert officers.company_name == "Muster GmbH"
        assert len(officers.current_officers) == 2
        assert officers.past_officers == []

    @respx.mock
    @pytest.mark.asyncio
    async def test_get_officers_with_historical(self, client, hrai_company_response):
        respx.get("https://handelsregister.ai/api/v1/fetch-organization").mock(
            return_value=httpx.Response(200, json=hrai_company_response)
        )
        officers = await client.get_officers(entity_id="abc123", include_historical=True)
        assert len(officers.past_officers) == 1
        assert officers.past_officers[0].name == "Hans Altmann"
        assert officers.past_officers[0].is_current is False


class TestHRAIGetAuszug:
    @respx.mock
    @pytest.mark.asyncio
    async def test_get_auszug(self, client, hrai_company_response):
        respx.get("https://handelsregister.ai/api/v1/fetch-organization").mock(
            return_value=httpx.Response(200, json=hrai_company_response)
        )
        auszug = await client.get_auszug(entity_id="abc123")
        assert auszug.company_name == "Muster GmbH"
        assert "HANDELSREGISTERAUSZUG" in auszug.auszug_text
        assert "Muster GmbH" in auszug.auszug_text
        assert auszug.pdf_available is True
        assert len(auszug.sections) > 0


class TestHRAIAvailability:
    def test_available_with_key(self):
        client = HRAIClient(api_key="test_key")
        assert client.is_available() is True

    def test_not_available_without_key(self):
        client = HRAIClient(api_key="")
        assert client.is_available() is False
