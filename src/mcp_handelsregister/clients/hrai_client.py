from __future__ import annotations

import logging

import httpx

from ..models.company import (
    Address,
    AuszugSection,
    CompanyDetails,
    CompanySearchResult,
    HandelsregisterAuszug,
    Registration,
    ShareCapital,
)
from ..models.financials import CompanyFinancials
from ..models.officers import CompanyOfficers, Officer, Shareholder
from ..models.search import SearchFilters
from ..utils.errors import AuthenticationError, CompanyNotFoundError, CreditExhaustedError, DataSourceUnavailableError

logger = logging.getLogger(__name__)

DATA_SOURCE = "handelsregister.ai"


class HRAIClient:
    """handelsregister.ai API client (primary data source)."""

    BASE_URL = "https://handelsregister.ai/api/v1"

    def __init__(self, api_key: str, timeout: int = 90):
        self._api_key = api_key
        self._client = httpx.AsyncClient(
            base_url=self.BASE_URL,
            headers={
                "x-api-key": api_key,
                "User-Agent": "mcp-handelsregister/0.1.0",
            },
            timeout=timeout,
        )

    def is_available(self) -> bool:
        return bool(self._api_key)

    async def _request(self, method: str, path: str, **kwargs) -> dict:
        resp = await self._client.request(method, path, **kwargs)
        if resp.status_code == 401:
            raise AuthenticationError()
        if resp.status_code == 402:
            raise CreditExhaustedError()
        resp.raise_for_status()
        return resp.json()

    async def search(
        self,
        query: str,
        filters: SearchFilters | None = None,
        max_results: int = 10,
    ) -> list[CompanySearchResult]:
        params: dict = {"q": query, "limit": min(max_results, 50)}

        if filters:
            filter_parts = []
            if filters.city:
                params["q"] = f"{query} {filters.city}"
            if filters.register_type:
                filter_parts.append(f"register_type:{filters.register_type}")
            if filter_parts:
                params["filters"] = ",".join(filter_parts)

        data = await self._request("GET", "/search-organizations", params=params)

        results = []
        for item in data if isinstance(data, list) else data.get("results", data.get("data", [])):
            results.append(self._map_search_result(item))
        return results

    async def get_company(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        register_number: str | None = None,
        register_court: str | None = None,
    ) -> CompanyDetails:
        q = self._build_query(entity_id, query, register_number, register_court)
        data = await self._request(
            "GET",
            "/fetch-organization",
            params={"q": q, "feature": "related_persons"},
        )
        return self._map_company_details(data)

    async def get_auszug(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        document_type: str = "AD",
    ) -> HandelsregisterAuszug:
        q = self._build_query(entity_id, query)

        # Fetch structured data with publications feature
        data = await self._request(
            "GET",
            "/fetch-organization",
            params={"q": q, "feature": "publications"},
        )

        company = self._map_company_details(data)
        sections = self._build_auszug_sections(company, data)
        auszug_text = self._format_auszug_text(company, sections, document_type)

        return HandelsregisterAuszug(
            company_name=company.name,
            registration_court=company.registration.court if company.registration else None,
            registration_number=company.registration.number if company.registration else None,
            document_type=document_type,
            auszug_text=auszug_text,
            sections=sections,
            data_source=DATA_SOURCE,
            pdf_available=True,
        )

    async def get_officers(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        include_historical: bool = False,
        include_shareholders: bool = True,
    ) -> CompanyOfficers:
        q = self._build_query(entity_id, query)
        data = await self._request(
            "GET",
            "/fetch-organization",
            params={"q": q, "feature": "related_persons"},
        )

        company_name = data.get("name", "")
        eid = data.get("entity_id", "")

        current = [
            self._map_officer(p, is_current=True)
            for p in data.get("current_related_persons", [])
        ]
        past = []
        if include_historical:
            past = [
                self._map_officer(p, is_current=False)
                for p in data.get("past_related_persons", [])
            ]

        shareholders = []
        if include_shareholders:
            for p in data.get("shareholders", data.get("current_related_persons", [])):
                role = self._extract_role(p)
                if "gesellschafter" in role.lower() or "shareholder" in role.lower():
                    shareholders.append(self._map_shareholder(p))

        return CompanyOfficers(
            company_name=company_name,
            entity_id=eid,
            current_officers=current,
            past_officers=past,
            shareholders=shareholders,
            data_source=DATA_SOURCE,
        )

    async def get_financials(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        year: int | None = None,
    ) -> CompanyFinancials:
        """Placeholder — HRAI financials (balance_sheet_accounts) will be implemented in V2."""
        raise DataSourceUnavailableError("handelsregister.ai Finanzdaten sind noch nicht implementiert (V2)")

    # --- Mapping helpers ---

    def _build_query(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        register_number: str | None = None,
        register_court: str | None = None,
    ) -> str:
        if entity_id:
            return entity_id
        if query:
            return query
        if register_number and register_court:
            return f"{register_number} {register_court}"
        if register_number:
            return register_number
        raise CompanyNotFoundError("Kein Suchkriterium angegeben")

    def _map_search_result(self, item: dict) -> CompanySearchResult:
        reg = item.get("registration", {}) or {}
        addr = item.get("address", {}) or {}
        return CompanySearchResult(
            entity_id=str(item.get("entity_id", item.get("id", ""))),
            name=item.get("name", ""),
            legal_form=item.get("legal_form_name", item.get("legal_form", None)),
            registration_court=reg.get("court", reg.get("register_court", None)),
            registration_number=reg.get("register_number", reg.get("number", None)),
            registration_type=reg.get("register_type", reg.get("type", None)),
            city=addr.get("city", item.get("city", None)),
            postal_code=addr.get("postal_code", item.get("postal_code", None)),
            status=item.get("status", None),
            data_source=DATA_SOURCE,
        )

    def _map_company_details(self, data: dict) -> CompanyDetails:
        reg_data = data.get("registration", {}) or {}
        addr_data = data.get("address", {}) or {}

        registration = Registration(
            court=reg_data.get("court", reg_data.get("register_court")),
            number=reg_data.get("register_number", reg_data.get("number")),
            type=reg_data.get("register_type", reg_data.get("type")),
            date=reg_data.get("registration_date", reg_data.get("date")),
        )

        address = Address(
            street=addr_data.get("street"),
            postal_code=addr_data.get("postal_code"),
            city=addr_data.get("city"),
            formatted=data.get("formatted_address"),
        )

        capital_data = data.get("capital", data.get("share_capital", {})) or {}
        share_capital = None
        if capital_data:
            share_capital = ShareCapital(
                amount=str(capital_data.get("amount", "")) if capital_data.get("amount") else None,
                currency=capital_data.get("currency", "EUR"),
                type=capital_data.get("type"),
            )

        current_officers = [
            self._map_officer(p, is_current=True)
            for p in data.get("current_related_persons", [])
        ]

        return CompanyDetails(
            entity_id=str(data.get("entity_id", "")),
            name=data.get("name", ""),
            legal_form=data.get("legal_form_name", data.get("legal_form")),
            status=data.get("status"),
            is_active=data.get("is_active"),
            registration=registration,
            address=address,
            purpose=data.get("purpose"),
            share_capital=share_capital,
            current_officers=current_officers,
            data_source=DATA_SOURCE,
        )

    def _extract_role(self, person: dict) -> str:
        role = person.get("role", {})
        if isinstance(role, dict):
            de = role.get("de", {})
            if isinstance(de, dict):
                return de.get("long", de.get("short", ""))
            en = role.get("en", {})
            if isinstance(en, dict):
                return en.get("long", en.get("short", ""))
            return str(role)
        return str(role)

    def _map_officer(self, person: dict, is_current: bool) -> Officer:
        return Officer(
            name=person.get("name", ""),
            role=self._extract_role(person),
            date_from=person.get("date_from", person.get("start_date")),
            date_to=person.get("date_to", person.get("end_date")),
            birth_date=person.get("birth_date"),
            city_of_residence=person.get("city", person.get("city_of_residence")),
            is_current=is_current,
        )

    def _map_shareholder(self, person: dict) -> Shareholder:
        share = person.get("share", {}) or {}
        return Shareholder(
            name=person.get("name", ""),
            share_amount=str(share.get("amount", "")) if share.get("amount") else None,
            share_percentage=share.get("percentage"),
            share_type=share.get("type"),
            shareholder_type=person.get("person_type"),
        )

    def _build_auszug_sections(self, company: CompanyDetails, raw: dict) -> list[AuszugSection]:
        sections = []

        sections.append(AuszugSection(
            number="1",
            title="Firma",
            content=company.name,
        ))

        officers_text = ""
        for o in company.current_officers:
            detail = f" ({o.role_detail})" if o.role_detail else ""
            officers_text += f"  {o.name}, {o.role}{detail}\n"
        if officers_text:
            sections.append(AuszugSection(
                number="2",
                title="Geschaeftsfuehrer / Vertretungsberechtigte",
                content=officers_text.strip(),
            ))

        if company.address:
            addr = company.address
            addr_text = addr.formatted or ""
            if not addr_text:
                parts = [p for p in [addr.street, f"{addr.postal_code or ''} {addr.city or ''}".strip()] if p]
                addr_text = ", ".join(parts)
            if addr_text:
                sections.append(AuszugSection(
                    number="3",
                    title="Sitz / Geschaeftsanschrift",
                    content=addr_text,
                ))

        if company.purpose:
            sections.append(AuszugSection(
                number="4",
                title="Gegenstand des Unternehmens",
                content=company.purpose,
            ))

        if company.share_capital and company.share_capital.amount:
            cap = company.share_capital
            sections.append(AuszugSection(
                number="5",
                title=cap.type or "Stammkapital",
                content=f"{cap.amount} {cap.currency}",
            ))

        if company.legal_form:
            sections.append(AuszugSection(
                number="6",
                title="Rechtsform",
                content=company.legal_form,
            ))

        return sections

    def _format_auszug_text(
        self,
        company: CompanyDetails,
        sections: list[AuszugSection],
        document_type: str,
    ) -> str:
        lines = []
        lines.append("=" * 60)
        lines.append(f"HANDELSREGISTERAUSZUG ({'Aktueller Abdruck' if document_type == 'AD' else 'Chronologischer Abdruck'})")
        lines.append("=" * 60)

        if company.registration:
            reg = company.registration
            lines.append(f"Registergericht: {reg.court or 'k.A.'}")
            lines.append(f"Registernummer:  {reg.type or ''} {reg.number or 'k.A.'}".strip())
        lines.append("")

        for section in sections:
            lines.append(f"--- {section.number}. {section.title} ---")
            lines.append(section.content)
            lines.append("")

        lines.append("=" * 60)
        lines.append("Quelle: handelsregister.ai (strukturierter Auszug basierend auf Registerdaten)")
        lines.append("Hinweis: Dies ist kein amtlicher Auszug.")
        return "\n".join(lines)

    async def close(self):
        await self._client.aclose()
