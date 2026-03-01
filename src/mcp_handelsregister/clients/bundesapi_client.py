"""Client for direct HTML scraping of handelsregister.de (free source, no API key needed)."""

from __future__ import annotations

import logging
import re
import time

import httpx

from ..models.company import (
    AuszugSection,
    CompanyDetails,
    CompanySearchResult,
    HandelsregisterAuszug,
    Registration,
)
from ..models.officers import CompanyOfficers
from ..models.search import SearchFilters
from ..utils.errors import CompanyNotFoundError, RateLimitError

logger = logging.getLogger(__name__)

DATA_SOURCE = "bundesAPI (handelsregister.de)"

# handelsregister.de URLs (JSF application)
BASE_URL = "https://www.handelsregister.de/rp_web"
WELCOME_URL = f"{BASE_URL}/welcome.xhtml"
SEARCH_URL = f"{BASE_URL}/normalesuche/welcome.xhtml"


class RateLimiter:
    """Token-bucket rate limiter: max_calls per period (seconds)."""

    def __init__(self, max_calls: int = 60, period: float = 3600.0):
        self._max_calls = max_calls
        self._period = period
        self._calls: list[float] = []

    def acquire(self) -> bool:
        now = time.monotonic()
        self._calls = [t for t in self._calls if now - t < self._period]
        if len(self._calls) >= self._max_calls:
            return False
        self._calls.append(now)
        return True


class BundesAPIClient:
    """Client using direct HTTP requests to handelsregister.de (free, no API key needed).

    The handelsregister.de website is a JSF (Java Server Faces) application
    that requires multi-step form navigation:
    1. GET welcome page -> establish session + get ViewState
    2. POST to navigate from welcome to search page
    3. POST search form with query + ViewState -> get results
    """

    def __init__(self, rate_limit: int = 60):
        self._rate_limiter = RateLimiter(max_calls=rate_limit)
        self._client = httpx.AsyncClient(
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "de-DE,de;q=0.9,en;q=0.5",
            },
            timeout=60,
            follow_redirects=True,
        )

    def is_available(self) -> bool:
        return True

    def _check_rate_limit(self):
        if not self._rate_limiter.acquire():
            raise RateLimitError()

    @staticmethod
    def _extract_viewstate(html: str, form_id: str) -> str | None:
        """Extract javax.faces.ViewState from a specific form by its HTML id.

        JSF pages have multiple forms, each with their own ViewState.
        We need the ViewState from the correct form to submit it back.
        """
        try:
            from bs4 import BeautifulSoup
        except ImportError:
            logger.warning("beautifulsoup4 not installed")
            return None

        soup = BeautifulSoup(html, "html.parser")
        form = soup.find("form", id=form_id) or soup.find("form", {"name": form_id})
        if not form:
            logger.debug("Form '%s' not found in HTML", form_id)
            return None

        vs_input = form.find("input", {"name": "javax.faces.ViewState"})
        if vs_input:
            return vs_input.get("value")
        return None

    async def _search_raw(
        self, query: str, filters: SearchFilters | None = None, _retries: int = 2,
    ) -> str:
        """Perform search on handelsregister.de using JSF multi-step navigation.

        Returns the HTML of the results page.
        Retries on transient connection errors (server disconnects).
        """
        import asyncio as _asyncio

        self._check_rate_limit()

        for attempt in range(_retries + 1):
            try:
                return await self._execute_search(query, filters)
            except (httpx.RemoteProtocolError, httpx.ConnectError) as exc:
                if attempt < _retries:
                    wait = 2 ** attempt  # 1s, 2s
                    logger.warning(
                        "handelsregister.de connection error (attempt %d/%d), retrying in %ds: %s",
                        attempt + 1, _retries + 1, wait, exc,
                    )
                    await _asyncio.sleep(wait)
                else:
                    raise
        return ""  # unreachable, but keeps mypy happy

    async def _execute_search(self, query: str, filters: SearchFilters | None = None) -> str:
        """Internal: execute the 3-step JSF search flow."""
        import asyncio as _asyncio

        # Step 1: GET welcome page -> establish session (JSESSIONID) + ViewState
        logger.debug("Step 1: GET welcome page")
        r1 = await self._client.get(WELCOME_URL)
        r1.raise_for_status()

        vs_navi = self._extract_viewstate(r1.text, "naviForm")
        if not vs_navi:
            logger.error("Failed to extract ViewState from naviForm on welcome page")
            return ""

        # Brief delay between JSF steps — handelsregister.de disconnects on rapid-fire requests
        await _asyncio.sleep(0.5)

        # Step 2: POST to navigate to the search page (JSF navigation link)
        logger.debug("Step 2: Navigate to search page via naviForm")
        r2 = await self._client.post(
            WELCOME_URL,
            data={
                "naviForm": "naviForm",
                "naviForm:normaleSucheLink": "",
                "javax.faces.ViewState": vs_navi,
            },
        )
        r2.raise_for_status()

        # Now on /rp_web/normalesuche/welcome.xhtml
        vs_search = self._extract_viewstate(r2.text, "form")
        if not vs_search:
            logger.error("Failed to extract ViewState from search form")
            return ""

        # Brief delay before submitting the search form
        await _asyncio.sleep(0.5)

        # Step 3: Submit the search form with query and filters
        logger.debug("Step 3: Submit search for '%s'", query)
        form_data = {
            "form": "form",
            "form:schlagwoerter": query,
            "form:schlagwortOptionen": "1",  # 1=all words, 2=min one, 3=exact
            "suchTyp": "n",
            "form:registerArt_focus": "",
            "form:registerArt_input": "",
            "form:registerNummer": "",
            "form:registergericht_focus": "",
            "form:registergericht_input": "",
            "form:NiederlassungSitz": "",
            "form:ergebnisseProSeite_focus": "",
            "form:ergebnisseProSeite_input": "50",
            "form:btnSuche": "",
            "javax.faces.ViewState": vs_search,
        }

        # Apply search filters
        if filters:
            if filters.register_type:
                form_data["form:registerArt_input"] = filters.register_type
            if filters.register_court:
                form_data["form:registergericht_input"] = filters.register_court
            if filters.city:
                form_data["form:NiederlassungSitz"] = filters.city

        r3 = await self._client.post(SEARCH_URL, data=form_data)
        r3.raise_for_status()
        return r3.text

    @staticmethod
    def _parse_registration_text(text: str) -> dict:
        """Parse registration info like 'BayernAmtsgericht Muenchen HRB 6684'.

        The format from handelsregister.de is:
          {BundeslandPrefix}Amtsgericht {Stadt} {RegisterArt} {RegisterNummer}

        Returns dict with keys: court, register_type, register_number.
        """
        result: dict[str, str] = {}

        # Find register type (HRA, HRB, GnR, PR, VR) and everything after as number
        reg_match = re.search(r'\b(HRA|HRB|GnR|PR|VR)\s+(.+)$', text.strip())
        if reg_match:
            result["register_type"] = reg_match.group(1)
            result["register_number"] = reg_match.group(2).strip()

            # Court: extract "Amtsgericht {Stadt}" from before the register type
            before_reg = text[:reg_match.start()].strip()
            court_match = re.search(
                r'(Amtsgericht\s+.+)',
                before_reg,
            )
            if court_match:
                result["court"] = court_match.group(1).strip()
            else:
                result["court"] = before_reg

        return result

    def _parse_search_results(self, html: str) -> list[dict]:
        """Parse PrimeFaces search result tables from handelsregister.de.

        Each company generates 3 tables with IDs like:
          - ...selectedSuchErgebnisFormTable:N:j_idt213  (main result)
          - ...selectedSuchErgebnisFormTable:N:j_idt247  (history header)
          - ...selectedSuchErgebnisFormTable:N:j_idt251  (history entries)

        We only parse the main result tables. These are identified by having
        registration info ("Amtsgericht") in the first row.

        Main table structure:
          Row 0: single cell with registration info
                 e.g. "BayernAmtsgericht Muenchen HRB 6684"
          Row 1: cells with [name, city, status, document_links]
          Row 2+: inline history (ignored)
        """
        try:
            from bs4 import BeautifulSoup
        except ImportError:
            logger.warning("beautifulsoup4 not installed, search parsing disabled")
            return []

        soup = BeautifulSoup(html, "html.parser")
        results = []

        # Find all result tables (PrimeFaces panel grids)
        tables = soup.find_all(
            "table",
            id=lambda x: x is not None and "selectedSuchErgebnisFormTable" in x,
        )

        if not tables:
            logger.debug("No result tables found in HTML")
            return results

        for table in tables:
            rows = table.find_all("tr")
            if len(rows) < 2:
                continue

            # Only process main result tables (first row contains "Amtsgericht")
            # This skips history header tables and history entry tables
            first_cell_text = ""
            first_cells = rows[0].find_all("td")
            if first_cells:
                first_cell_text = first_cells[0].get_text(strip=True)

            if "Amtsgericht" not in first_cell_text:
                continue

            company: dict = {}

            # Row 0: registration info (single cell)
            company.update(self._parse_registration_text(first_cell_text))

            # Row 1: company data [name, city, status, doc_links]
            data_cells = rows[1].find_all("td")
            texts = [cell.get_text(strip=True) for cell in data_cells]

            if len(texts) >= 1:
                company["name"] = texts[0]
            if len(texts) >= 2:
                company["city"] = texts[1]
            if len(texts) >= 3:
                company["status"] = texts[2]

            if company.get("name"):
                results.append(company)

        return results

    async def search(
        self,
        query: str,
        filters: SearchFilters | None = None,
        max_results: int = 10,
    ) -> list[CompanySearchResult]:
        html = await self._search_raw(query, filters)
        raw_results = self._parse_search_results(html)

        results = []
        for item in raw_results[:max_results]:
            reg_type = item.get("register_type", "")
            reg_number = item.get("register_number", "")
            court = item.get("court", "")

            # Build unique entity_id from court + register type + number
            entity_id = f"{court}_{reg_type}_{reg_number}".replace(" ", "_")

            results.append(CompanySearchResult(
                entity_id=entity_id,
                name=item.get("name", ""),
                registration_court=court or None,
                registration_number=reg_number or None,
                registration_type=reg_type or None,
                city=item.get("city") or None,
                status=item.get("status") or None,
                data_source=DATA_SOURCE,
            ))

        return results

    async def get_company(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        register_number: str | None = None,
        register_court: str | None = None,
    ) -> CompanyDetails:
        search_query = query or register_number or ""
        if not search_query and entity_id:
            # Try to extract a usable query from the entity_id
            search_query = entity_id.replace("_", " ")

        if not search_query:
            raise CompanyNotFoundError()

        filters = SearchFilters(register_court=register_court)
        results = await self.search(search_query, filters=filters, max_results=1)

        if not results:
            raise CompanyNotFoundError(search_query)

        r = results[0]
        return CompanyDetails(
            entity_id=r.entity_id,
            name=r.name,
            status=r.status,
            city=r.city,
            registration=Registration(
                court=r.registration_court,
                number=r.registration_number,
                type=r.registration_type,
            ),
            data_source=DATA_SOURCE,
        )

    async def get_auszug(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        document_type: str = "AD",
    ) -> HandelsregisterAuszug:
        company = await self.get_company(entity_id=entity_id, query=query)

        sections = [
            AuszugSection(number="1", title="Firma", content=company.name),
        ]
        if company.registration and company.registration.court:
            sections.append(AuszugSection(
                number="2",
                title="Registergericht",
                content=f"{company.registration.court} {company.registration.type or ''} {company.registration.number or ''}".strip(),
            ))
        if company.status:
            sections.append(AuszugSection(
                number="3",
                title="Status",
                content=company.status,
            ))

        lines = []
        lines.append("=" * 60)
        lines.append("HANDELSREGISTERAUSZUG (vereinfacht)")
        lines.append("=" * 60)
        for s in sections:
            lines.append(f"--- {s.number}. {s.title} ---")
            lines.append(s.content)
            lines.append("")
        lines.append("=" * 60)
        lines.append("Quelle: handelsregister.de (eingeschraenkte Daten)")
        lines.append("Hinweis: Fuer vollstaendige Daten handelsregister.ai API-Key hinterlegen.")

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

    async def get_officers(
        self,
        entity_id: str | None = None,
        query: str | None = None,
        include_historical: bool = False,
        include_shareholders: bool = True,
    ) -> CompanyOfficers:
        # handelsregister.de does not provide officer/shareholder data in search results
        company = await self.get_company(entity_id=entity_id, query=query)

        return CompanyOfficers(
            company_name=company.name,
            entity_id=company.entity_id,
            current_officers=[],
            past_officers=[],
            shareholders=[],
            data_source=DATA_SOURCE,
        )

    async def close(self):
        await self._client.aclose()
