from __future__ import annotations

from typing import Protocol

from ..models.company import CompanyDetails, CompanySearchResult, HandelsregisterAuszug
from ..models.financials import CompanyFinancials
from ..models.officers import CompanyOfficers
from ..models.search import SearchFilters


class HandelsregisterClient(Protocol):
    """Protocol that all data source clients must implement."""

    async def search(
        self,
        query: str,
        filters: SearchFilters | None = None,
        max_results: int = 10,
    ) -> list[CompanySearchResult]: ...

    async def get_company(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        register_number: str | None = None,
        register_court: str | None = None,
    ) -> CompanyDetails: ...

    async def get_auszug(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        document_type: str = "AD",
    ) -> HandelsregisterAuszug: ...

    async def get_officers(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        include_historical: bool = False,
        include_shareholders: bool = True,
    ) -> CompanyOfficers: ...

    async def get_financials(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        year: int | None = None,
    ) -> CompanyFinancials: ...

    def is_available(self) -> bool: ...
