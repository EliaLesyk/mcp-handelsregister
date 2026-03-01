"""OpenRegister.de API client — structured Gesellschafter & company data (free tier: 50 calls/month)."""

from __future__ import annotations

import logging

from openregister import AsyncOpenregister
from openregister import AuthenticationError as ORegAuthError
from openregister import NotFoundError as ORegNotFoundError
from openregister import RateLimitError as ORegRateLimitError

from ..models.company import (
    Address,
    AuszugSection,
    CompanyDetails,
    CompanySearchResult,
    HandelsregisterAuszug,
    Registration,
    ShareCapital,
)
from ..models.financials import (
    Bilanz,
    CompanyFinancials,
    FinancialLineItem,
    GuV,
    Jahresabschluss,
)
from ..models.officers import CompanyOfficers, Officer, Shareholder
from ..models.search import SearchFilters
from ..utils.errors import (
    AuthenticationError,
    CompanyNotFoundError,
    RateLimitError,
)

logger = logging.getLogger(__name__)

DATA_SOURCE = "OpenRegister.de"

# Map OpenRegister roles to German labels
_ROLE_LABELS: dict[str, str] = {
    "DIRECTOR": "Geschäftsführer",
    "PROKURA": "Prokurist",
    "SHAREHOLDER": "Gesellschafter",
    "OWNER": "Inhaber",
    "PARTNER": "Gesellschafter (Personengesellschaft)",
    "PERSONAL_LIABLE_DIRECTOR": "Persönlich haftender Gesellschafter",
    "LIQUIDATOR": "Liquidator",
    "OTHER": "Sonstige",
}


class OpenRegisterClient:
    """Client for OpenRegister.de API — provides Gesellschafter, Management, and structured company data.

    Free tier: 50 API calls/month, no credit card required.
    Requires an API key from https://openregister.de/pricing.
    """

    def __init__(self, api_key: str):
        self._api_key = api_key
        self._client = AsyncOpenregister(api_key=api_key)

    def is_available(self) -> bool:
        return bool(self._api_key)

    # ------------------------------------------------------------------
    # search
    # ------------------------------------------------------------------

    async def search(
        self,
        query: str,
        filters: SearchFilters | None = None,
        max_results: int = 10,
    ) -> list[CompanySearchResult]:
        try:
            resp = await self._client.search.find_companies_v1(
                query={"value": query},
                pagination={"page": 1, "per_page": min(max_results, 50)},
            )
        except ORegAuthError as exc:
            raise AuthenticationError() from exc
        except ORegRateLimitError as exc:
            raise RateLimitError("OpenRegister Rate-Limit erreicht (50/Monat im Free Tier)") from exc

        results: list[CompanySearchResult] = []
        for item in resp.results or []:
            # Apply local filters
            if filters:
                if filters.register_type and item.register_type != filters.register_type:
                    continue
                if filters.register_court and filters.register_court.lower() not in item.register_court.lower():
                    continue

            results.append(CompanySearchResult(
                entity_id=item.company_id,
                name=item.name,
                legal_form=item.legal_form,
                registration_court=item.register_court,
                registration_number=item.register_number,
                registration_type=item.register_type,
                status="aktiv" if item.active else "inaktiv",
                data_source=DATA_SOURCE,
            ))

        return results[:max_results]

    # ------------------------------------------------------------------
    # get_company
    # ------------------------------------------------------------------

    async def get_company(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        register_number: str | None = None,
        register_court: str | None = None,
    ) -> CompanyDetails:
        company_id = await self._resolve_company_id(entity_id, query, register_number, register_court)

        try:
            data = await self._client.company.get_details_v1(company_id)
        except ORegNotFoundError as exc:
            raise CompanyNotFoundError(query or entity_id or "") from exc
        except ORegAuthError as exc:
            raise AuthenticationError() from exc
        except ORegRateLimitError as exc:
            raise RateLimitError("OpenRegister Rate-Limit erreicht") from exc

        # Map registration
        registration = None
        if data.register:
            registration = Registration(
                court=data.register.register_court,
                number=data.register.register_number,
                type=data.register.register_type,
            )

        # Map address
        address = None
        if data.address:
            address = Address(
                street=data.address.street,
                postal_code=data.address.postal_code,
                city=data.address.city,
                formatted=data.address.formatted_value,
            )

        # Map capital
        share_capital = None
        if data.capital:
            share_capital = ShareCapital(
                amount=str(data.capital.amount),
                currency=data.capital.currency,
            )

        # Map officers from representation[]
        current_officers = []
        for rep in data.representation or []:
            if rep.end_date:
                continue  # skip historical
            officer = Officer(
                name=rep.name,
                role=_ROLE_LABELS.get(rep.role, rep.role),
                date_from=rep.start_date,
                date_to=rep.end_date,
                is_current=True,
            )
            if rep.natural_person:
                officer.city_of_residence = getattr(rep.natural_person, "city", None)
                officer.birth_date = getattr(rep.natural_person, "date_of_birth", None)
            current_officers.append(officer)

        # Map status
        status_map = {"active": "aktiv", "inactive": "inaktiv", "liquidation": "in Liquidation"}

        return CompanyDetails(
            entity_id=data.id,
            name=data.name.name if data.name else "",
            legal_form=data.legal_form,
            status=status_map.get(data.status, data.status) if data.status else None,
            is_active=data.status == "active" if data.status else None,
            registration=registration,
            address=address,
            purpose=data.purpose.purpose if data.purpose else None,
            share_capital=share_capital,
            current_officers=current_officers,
            data_source=DATA_SOURCE,
        )

    # ------------------------------------------------------------------
    # get_officers  (Gesellschafter + Geschäftsführer)
    # ------------------------------------------------------------------

    async def get_officers(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        include_historical: bool = False,
        include_shareholders: bool = True,
    ) -> CompanyOfficers:
        company_id = await self._resolve_company_id(entity_id, query)

        try:
            details = await self._client.company.get_details_v1(company_id)
        except ORegNotFoundError as exc:
            raise CompanyNotFoundError(query or entity_id or "") from exc
        except ORegAuthError as exc:
            raise AuthenticationError() from exc
        except ORegRateLimitError as exc:
            raise RateLimitError("OpenRegister Rate-Limit erreicht") from exc

        company_name = details.name.name if details.name else ""

        # Officers from representation[]
        current_officers: list[Officer] = []
        past_officers: list[Officer] = []
        for rep in details.representation or []:
            officer = Officer(
                name=rep.name,
                role=_ROLE_LABELS.get(rep.role, rep.role),
                date_from=rep.start_date,
                date_to=rep.end_date,
                is_current=not bool(rep.end_date),
            )
            if rep.natural_person:
                officer.city_of_residence = getattr(rep.natural_person, "city", None)
                officer.birth_date = getattr(rep.natural_person, "date_of_birth", None)

            if rep.end_date:
                if include_historical:
                    past_officers.append(officer)
            else:
                current_officers.append(officer)

        # Shareholders from owners endpoint
        shareholders: list[Shareholder] = []
        if include_shareholders:
            try:
                owners_resp = await self._client.company.get_owners_v1(company_id)
                for owner in owners_resp.owners or []:
                    shareholders.append(Shareholder(
                        name=owner.name,
                        share_amount=str(owner.nominal_share) if owner.nominal_share else None,
                        share_percentage=owner.percentage_share,
                        share_type=owner.relation_type,
                        shareholder_type=(
                            "natürliche Person" if owner.type == "natural_person"
                            else "juristische Person"
                        ),
                    ))
            except (ORegNotFoundError, ORegRateLimitError, ORegAuthError) as exc:
                logger.warning("OpenRegister owners endpoint failed: %s", exc)
            except Exception as exc:
                # owners endpoint may not be supported for all legal forms
                logger.debug("Owners not available for %s: %s", company_id, exc)

        return CompanyOfficers(
            company_name=company_name,
            entity_id=company_id,
            current_officers=current_officers,
            past_officers=past_officers,
            shareholders=shareholders,
            data_source=DATA_SOURCE,
        )

    # ------------------------------------------------------------------
    # get_auszug
    # ------------------------------------------------------------------

    async def get_auszug(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        document_type: str = "AD",
    ) -> HandelsregisterAuszug:
        company = await self.get_company(entity_id=entity_id, query=query)

        sections: list[AuszugSection] = []

        sections.append(AuszugSection(number="1", title="Firma", content=company.name))

        if company.registration and company.registration.court:
            reg = company.registration
            sections.append(AuszugSection(
                number="2",
                title="Registergericht",
                content=f"{reg.court} {reg.type or ''} {reg.number or ''}".strip(),
            ))

        if company.current_officers:
            officers_text = "\n".join(
                f"  {o.name}, {o.role}" for o in company.current_officers
            )
            sections.append(AuszugSection(
                number="3",
                title="Geschäftsführung / Vertretungsberechtigte",
                content=officers_text,
            ))

        if company.address:
            addr_text = company.address.formatted or ""
            if not addr_text:
                parts = [p for p in [
                    company.address.street,
                    f"{company.address.postal_code or ''} {company.address.city or ''}".strip(),
                ] if p]
                addr_text = ", ".join(parts)
            if addr_text:
                sections.append(AuszugSection(
                    number="4",
                    title="Sitz / Geschäftsanschrift",
                    content=addr_text,
                ))

        if company.purpose:
            sections.append(AuszugSection(
                number="5",
                title="Gegenstand des Unternehmens",
                content=company.purpose,
            ))

        if company.share_capital and company.share_capital.amount:
            cap = company.share_capital
            sections.append(AuszugSection(
                number="6",
                title=cap.type or "Stammkapital",
                content=f"{cap.amount} {cap.currency}",
            ))

        if company.legal_form:
            sections.append(AuszugSection(
                number="7",
                title="Rechtsform",
                content=company.legal_form,
            ))

        # Format text
        lines = [
            "=" * 60,
            f"HANDELSREGISTERAUSZUG ({'Aktueller Abdruck' if document_type == 'AD' else 'Chronologischer Abdruck'})",
            "=" * 60,
        ]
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
        lines.append("Quelle: OpenRegister.de (strukturiert, basierend auf Handelsregisterdaten)")

        return HandelsregisterAuszug(
            company_name=company.name,
            registration_court=company.registration.court if company.registration else None,
            registration_number=company.registration.number if company.registration else None,
            document_type=document_type,
            auszug_text="\n".join(lines),
            sections=sections,
            data_source=DATA_SOURCE,
            pdf_available=False,
        )

    # ------------------------------------------------------------------
    # get_financials  (Jahresabschluesse: Bilanz + GuV)
    # ------------------------------------------------------------------

    async def get_financials(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        year: int | None = None,
    ) -> CompanyFinancials:
        company_id = await self._resolve_company_id(entity_id, query)

        try:
            resp = await self._client.company.get_financials_v1(company_id)
        except ORegNotFoundError:
            # 404 = company exists but has no financial data published
            resp = None
        except ORegAuthError as exc:
            raise AuthenticationError() from exc
        except ORegRateLimitError as exc:
            raise RateLimitError("OpenRegister Rate-Limit erreicht") from exc

        reports: list[Jahresabschluss] = []
        for report in (resp.reports if resp else []) or []:
            # Optional year filter
            if year and not report.report_end_date.startswith(str(year)):
                continue

            bilanz = Bilanz(
                aktiva=self._map_report_rows(self._extract_rows(report.aktiva)),
                passiva=self._map_report_rows(self._extract_rows(report.passiva)),
            )
            guv = None
            guv_rows = self._extract_rows(report.guv)
            if guv_rows:
                guv = GuV(items=self._map_report_rows(guv_rows))

            reports.append(Jahresabschluss(
                report_id=report.report_id,
                fiscal_year_start=report.report_start_date,
                fiscal_year_end=report.report_end_date,
                consolidated=report.consolidated,
                bilanz=bilanz,
                guv=guv,
            ))

        # Sort newest first
        reports.sort(key=lambda r: r.fiscal_year_end, reverse=True)

        # Derive available years from report end dates (preserving order)
        available_years = list(dict.fromkeys(
            r.fiscal_year_end[:4] for r in reports
        ))

        # Get company name from details endpoint
        company_name = company_id
        try:
            details = await self._client.company.get_details_v1(company_id)
            company_name = details.name.name if details.name else company_id
        except Exception:
            pass  # company name is nice-to-have, not critical

        return CompanyFinancials(
            company_name=company_name,
            entity_id=company_id,
            reports=reports,
            available_years=available_years,
            data_source=DATA_SOURCE,
        )

    @staticmethod
    def _extract_rows(table) -> list:
        """Extract rows from a ReportTable — handles both SDK objects and raw dicts."""
        if table is None:
            return []
        if isinstance(table, dict):
            return table.get("rows", [])
        return getattr(table, "rows", []) or []

    @staticmethod
    def _map_report_rows(rows) -> list[FinancialLineItem]:
        """Convert OpenRegister ReportRow tree to FinancialLineItem tree.

        OpenRegister values are in cents (integers). Convert to EUR (float).
        Handles both SDK ReportRow objects and raw dicts from the API.
        """
        result: list[FinancialLineItem] = []
        for row in rows:
            if isinstance(row, dict):
                name = row.get("name", "")
                label = row.get("formatted_name", name)
                current = row.get("current_value")
                previous = row.get("previous_value")
                children = row.get("children", [])
            else:
                name = row.name
                label = row.formatted_name
                current = row.current_value
                previous = row.previous_value
                children = row.children or []

            item = FinancialLineItem(
                name=name,
                label=label,
                value=current / 100.0 if current is not None else None,
                previous_value=previous / 100.0 if previous is not None else None,
                children=OpenRegisterClient._map_report_rows(children) if children else [],
            )
            result.append(item)
        return result

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------

    async def _resolve_company_id(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        register_number: str | None = None,
        register_court: str | None = None,
    ) -> str:
        """Resolve various identifiers to an OpenRegister company_id (e.g. DE-HRB-F1103-267645)."""
        # Already an OpenRegister ID?
        if entity_id and entity_id.startswith("DE-"):
            return entity_id

        # Build search query
        search_query = query or ""
        if not search_query and register_number:
            search_query = register_number
        if not search_query and entity_id:
            search_query = entity_id.replace("_", " ")

        if not search_query:
            raise CompanyNotFoundError("Kein Suchkriterium angegeben")

        results = await self.search(
            search_query,
            filters=SearchFilters(register_court=register_court),
            max_results=1,
        )
        if not results:
            raise CompanyNotFoundError(search_query)

        return results[0].entity_id

    async def close(self):
        await self._client.close()
