"""3-tier data source orchestration: free → enriched → paid."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from ..models.company import CompanyDetails, CompanySearchResult, HandelsregisterAuszug
from ..models.financials import CompanyFinancials
from ..models.officers import CompanyOfficers
from ..models.search import SearchFilters
from ..utils.errors import (
    AuthenticationError,
    CreditExhaustedError,
    DataSourceUnavailableError,
)
from .bundesapi_client import BundesAPIClient
from .hrai_client import HRAIClient
from .openregister_client import OpenRegisterClient

logger = logging.getLogger(__name__)


class DataSourceRegistry:
    """Orchestrates 3-tier data source selection.

    Strategy by method:
    - search: free (unlimited) → enriched → paid  (saves OpenRegister credits)
    - get_company/get_officers/get_auszug: enriched (richer) → paid → free (minimal)

    Tier 1: handelsregister.de    (free, ~unlimited)  — search & identification
    Tier 2: OpenRegister.de       (free, 50/month)    — Gesellschafter & details
    Tier 3: handelsregister.ai    (paid)               — premium full access
    """

    def __init__(
        self,
        free: BundesAPIClient | None = None,
        enriched: OpenRegisterClient | None = None,
        paid: HRAIClient | None = None,
    ):
        self._free = free
        self._enriched = enriched
        self._paid = paid

    async def search(
        self,
        query: str,
        filters: SearchFilters | None = None,
        max_results: int = 10,
    ) -> list[CompanySearchResult]:
        # Search: free first (unlimited), then enriched, then paid
        return await self._try_sources(
            "search",
            [self._free, self._enriched, self._paid],
            query=query,
            filters=filters,
            max_results=max_results,
        )

    async def get_company(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        register_number: str | None = None,
        register_court: str | None = None,
    ) -> CompanyDetails:
        # Details: enriched first (has management+capital), then paid, then free
        return await self._try_sources(
            "get_company",
            [self._enriched, self._paid, self._free],
            entity_id=entity_id,
            query=query,
            register_number=register_number,
            register_court=register_court,
        )

    async def get_auszug(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        document_type: str = "AD",
    ) -> HandelsregisterAuszug:
        # Auszug: enriched first (structured), then paid, then free
        return await self._try_sources(
            "get_auszug",
            [self._enriched, self._paid, self._free],
            entity_id=entity_id,
            query=query,
            document_type=document_type,
        )

    async def get_officers(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        include_historical: bool = False,
        include_shareholders: bool = True,
    ) -> CompanyOfficers:
        # Officers: enriched first (has Gesellschafter!), then paid, then free
        return await self._try_sources(
            "get_officers",
            [self._enriched, self._paid, self._free],
            entity_id=entity_id,
            query=query,
            include_historical=include_historical,
            include_shareholders=include_shareholders,
        )

    async def get_financials(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        year: int | None = None,
    ) -> CompanyFinancials:
        # Financials: enriched (free, structured) then paid.
        # Note: free source (bundesAPI) has no financial data.
        return await self._try_sources(
            "get_financials",
            [self._enriched, self._paid],
            entity_id=entity_id,
            query=query,
            year=year,
        )

    def _needs_upgrade(self, method_name: str, result: Any) -> bool:
        """Check if the result is too sparse and should try the next source."""
        if method_name == "search":
            return isinstance(result, list) and len(result) == 0

        if method_name == "get_company":
            if isinstance(result, CompanyDetails):
                return not result.current_officers and not result.purpose
            return True

        if method_name == "get_officers":
            if isinstance(result, CompanyOfficers):
                return len(result.current_officers) == 0
            return True

        if method_name == "get_auszug":
            if isinstance(result, HandelsregisterAuszug):
                return len(result.sections) < 3
            return True

        if method_name == "get_financials":
            if isinstance(result, CompanyFinancials):
                return len(result.reports) == 0
            return True

        return False

    async def _try_sources(self, method_name: str, sources: list, **kwargs):
        """Try sources in order, moving to next if result is insufficient."""
        last_result = None
        last_error = None

        for source in sources:
            if source is None or not source.is_available():
                continue

            try:
                method = getattr(source, method_name)
                result = await method(**kwargs)

                if not self._needs_upgrade(method_name, result):
                    return result

                # Result is sparse, but keep it as fallback
                last_result = result
                source_name = type(source).__name__
                logger.info(
                    "%s: Ergebnis von %s unvollstaendig, versuche naechste Quelle",
                    method_name,
                    source_name,
                )

            except (AuthenticationError, CreditExhaustedError) as exc:
                logger.warning(
                    "Quelle %s fehlgeschlagen (%s): %s",
                    type(source).__name__,
                    type(exc).__name__,
                    exc,
                )
                last_error = exc
            except httpx.HTTPError as exc:
                logger.warning(
                    "Quelle %s HTTP-Fehler: %s",
                    type(source).__name__,
                    exc,
                )
                last_error = exc
            except Exception as exc:
                logger.warning(
                    "Quelle %s fehlgeschlagen: %s",
                    type(source).__name__,
                    exc,
                )
                last_error = exc

        # Return best available result, even if sparse
        if last_result is not None:
            return last_result

        if last_error:
            raise DataSourceUnavailableError() from last_error
        raise DataSourceUnavailableError(
            "Keine Datenquelle konfiguriert. Server benoetigt Internetzugang fuer handelsregister.de."
        )

    async def close(self):
        if self._free:
            await self._free.close()
        if self._enriched:
            await self._enriched.close()
        if self._paid:
            await self._paid.close()
