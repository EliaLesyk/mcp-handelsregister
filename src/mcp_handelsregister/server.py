"""MCP-Server fuer den Zugriff auf das deutsche Handelsregister."""

from __future__ import annotations

import logging

from mcp.server.fastmcp import FastMCP

from .clients.bundesapi_client import BundesAPIClient
from .clients.hrai_client import HRAIClient
from .clients.openregister_client import OpenRegisterClient
from .clients.registry import DataSourceRegistry
from .config import Settings
from .models.company import CompanyDetails, CompanySearchResult, HandelsregisterAuszug
from .models.officers import CompanyOfficers
from .models.search import SearchFilters
from .utils.errors import CompanyNotFoundError, DataSourceUnavailableError

settings = Settings()
logging.basicConfig(level=getattr(logging, settings.log_level, logging.INFO))
logger = logging.getLogger(__name__)

# 3-tier data source strategy:
# Tier 1 - handelsregister.de (free, unlimited): search & identification
# Tier 2 - OpenRegister.de (free, 50/month): Gesellschafter & enriched details
# Tier 3 - handelsregister.ai (paid): premium full access
free_source = BundesAPIClient(rate_limit=settings.free_rate_limit)
enriched_source = (
    OpenRegisterClient(api_key=settings.openregister_api_key)
    if settings.openregister_api_key and settings.use_openregister
    else None
)
paid_source = (
    HRAIClient(api_key=settings.api_key, timeout=settings.timeout)
    if settings.api_key and settings.use_paid_upgrade
    else None
)
registry = DataSourceRegistry(free=free_source, enriched=enriched_source, paid=paid_source)

mcp = FastMCP(
    "Handelsregister",
    instructions=(
        "MCP-Server fuer den Zugriff auf das deutsche Handelsregister. "
        "Ermoeglicht Unternehmenssuche, Abruf von Handelsregisterauszuegen, "
        "Unternehmensdaten und Informationen zu Geschaeftsfuehrern und Gesellschaftern. "
        "Optimiert fuer Steuerberater und Rechtsanwaelte."
    ),
)


@mcp.tool()
async def search_company(
    query: str,
    city: str | None = None,
    legal_form: str | None = None,
    register_type: str | None = None,
    register_court: str | None = None,
    max_results: int = 10,
) -> str:
    """Durchsucht das deutsche Handelsregister nach Unternehmen.

    Suche nach Firmenname, Ort, Rechtsform oder Registernummer.
    Gibt eine Liste passender Unternehmen mit Basisdaten zurueck.

    Args:
        query: Suchbegriff (Firmenname, Schlagwort). Mindestens 2 Zeichen.
        city: Optional - Stadt/Ort zur Eingrenzung.
        legal_form: Optional - Rechtsform (GmbH, AG, KG, OHG, etc.).
        register_type: Optional - Registerart (HRA, HRB, GnR, PR, VR).
        register_court: Optional - Registergericht.
        max_results: Maximale Anzahl Ergebnisse (1-50, Standard: 10).
    """
    if len(query.strip()) < 2:
        return "Fehler: Suchbegriff muss mindestens 2 Zeichen lang sein."

    filters = SearchFilters(
        city=city,
        legal_form=legal_form,
        register_type=register_type,
        register_court=register_court,
    )

    try:
        results = await registry.search(query, filters=filters, max_results=max_results)
    except DataSourceUnavailableError as e:
        return f"Fehler: {e.message_de}"

    if not results:
        return f"Keine Ergebnisse fuer '{query}' gefunden."

    lines = [f"Suchergebnisse fuer '{query}' ({len(results)} Treffer):\n"]
    for i, r in enumerate(results, 1):
        reg_info = ""
        if r.registration_court or r.registration_number:
            parts = [p for p in [r.registration_court, r.registration_type, r.registration_number] if p]
            reg_info = f" | Register: {' '.join(parts)}"

        status_info = f" | Status: {r.status}" if r.status else ""
        city_info = f" | {r.city}" if r.city else ""
        form_info = f" ({r.legal_form})" if r.legal_form else ""

        lines.append(f"{i}. {r.name}{form_info}{city_info}{reg_info}{status_info}")
        lines.append(f"   entity_id: {r.entity_id}")

    lines.append(f"\nDatenquelle: {results[0].data_source}")
    return "\n".join(lines)


@mcp.tool()
async def get_company_details(
    entity_id: str | None = None,
    company_name: str | None = None,
    register_number: str | None = None,
    register_court: str | None = None,
) -> str:
    """Ruft vollstaendige Unternehmensdaten aus dem Handelsregister ab.

    Rechtsform, Sitz, Registergericht, Registernummer, Unternehmensgegenstand,
    Stammkapital, Geschaeftsfuehrer und Gesellschafter.

    Benoetigt entweder entity_id (aus der Suche) oder company_name.

    Args:
        entity_id: ID aus Suchergebnis (bevorzugt).
        company_name: Firmenname (Alternative, wenn keine entity_id vorhanden).
        register_number: Registernummer (z.B. "12345").
        register_court: Registergericht (z.B. "Amtsgericht Muenchen").
    """
    if not entity_id and not company_name and not register_number:
        return "Fehler: Mindestens entity_id, company_name oder register_number erforderlich."

    try:
        company = await registry.get_company(
            entity_id=entity_id,
            query=company_name,
            register_number=register_number,
            register_court=register_court,
        )
    except CompanyNotFoundError as e:
        return f"Nicht gefunden: {e.message_de}"
    except DataSourceUnavailableError as e:
        return f"Fehler: {e.message_de}"

    lines = [f"=== {company.name} ===\n"]

    if company.legal_form:
        lines.append(f"Rechtsform:    {company.legal_form}")
    if company.status:
        active = " (aktiv)" if company.is_active else ""
        lines.append(f"Status:        {company.status}{active}")

    if company.registration:
        reg = company.registration
        parts = [p for p in [reg.court, reg.type, reg.number] if p]
        if parts:
            lines.append(f"Register:      {' '.join(parts)}")
        if reg.date:
            lines.append(f"Eingetragen:   {reg.date}")

    if company.address:
        addr = company.address
        addr_text = addr.formatted or ""
        if not addr_text:
            parts = [p for p in [addr.street, f"{addr.postal_code or ''} {addr.city or ''}".strip()] if p]
            addr_text = ", ".join(parts)
        if addr_text:
            lines.append(f"Anschrift:     {addr_text}")

    if company.purpose:
        lines.append(f"\nGegenstand:\n  {company.purpose}")

    if company.share_capital and company.share_capital.amount:
        cap = company.share_capital
        cap_type = cap.type or "Stammkapital"
        lines.append(f"\n{cap_type}: {cap.amount} {cap.currency}")

    if company.current_officers:
        lines.append("\nGeschaeftsfuehrer / Vertretungsberechtigte:")
        for o in company.current_officers:
            detail = f" ({o.role_detail})" if o.role_detail else ""
            date = f", seit {o.date_from}" if o.date_from else ""
            lines.append(f"  - {o.name}: {o.role}{detail}{date}")

    if company.current_shareholders:
        lines.append("\nGesellschafter:")
        for s in company.current_shareholders:
            share = ""
            if s.share_amount:
                share = f" ({s.share_amount} {s.share_type or ''})"
            elif s.share_percentage is not None:
                share = f" ({s.share_percentage}%)"
            lines.append(f"  - {s.name}{share}")

    lines.append(f"\nDatenquelle: {company.data_source}")
    return "\n".join(lines)


@mcp.tool()
async def get_handelsregister_auszug(
    entity_id: str | None = None,
    company_name: str | None = None,
    document_type: str = "AD",
) -> str:
    """Ruft einen Handelsregisterauszug ab.

    Gibt den formatierten Auszug-Text mit allen Abschnitten zurueck
    (Firma, Vertretung, Sitz, Gegenstand, Kapital, Gesellschafter).

    Unterstuetzt aktuellen Abdruck (AD) und chronologischen Abdruck (CD).

    Args:
        entity_id: ID aus Suchergebnis (bevorzugt).
        company_name: Firmenname (Alternative).
        document_type: "AD" fuer aktuellen Abdruck (Standard) oder "CD" fuer chronologischen Abdruck.
    """
    if not entity_id and not company_name:
        return "Fehler: entity_id oder company_name erforderlich."

    if document_type not in ("AD", "CD"):
        return "Fehler: document_type muss 'AD' oder 'CD' sein."

    try:
        auszug = await registry.get_auszug(
            entity_id=entity_id,
            query=company_name,
            document_type=document_type,
        )
    except CompanyNotFoundError as e:
        return f"Nicht gefunden: {e.message_de}"
    except DataSourceUnavailableError as e:
        return f"Fehler: {e.message_de}"

    return auszug.auszug_text


@mcp.tool()
async def get_company_officers(
    entity_id: str | None = None,
    company_name: str | None = None,
    include_historical: bool = False,
    include_shareholders: bool = True,
) -> str:
    """Ruft Geschaeftsfuehrer, Vorstaende, Prokuristen und Gesellschafter ab.

    Zeigt aktuelle und optional historische Personen mit Rollen,
    Bestelldatum und Beteiligungshoehe.

    Args:
        entity_id: ID aus Suchergebnis (bevorzugt).
        company_name: Firmenname (Alternative).
        include_historical: Auch ehemalige Personen anzeigen (Standard: false).
        include_shareholders: Gesellschafter anzeigen (Standard: true).
    """
    if not entity_id and not company_name:
        return "Fehler: entity_id oder company_name erforderlich."

    try:
        officers = await registry.get_officers(
            entity_id=entity_id,
            query=company_name,
            include_historical=include_historical,
            include_shareholders=include_shareholders,
        )
    except CompanyNotFoundError as e:
        return f"Nicht gefunden: {e.message_de}"
    except DataSourceUnavailableError as e:
        return f"Fehler: {e.message_de}"

    lines = [f"=== Personen: {officers.company_name} ===\n"]

    if officers.current_officers:
        lines.append("Aktuelle Vertretungsberechtigte:")
        for o in officers.current_officers:
            detail = f" ({o.role_detail})" if o.role_detail else ""
            date = f", seit {o.date_from}" if o.date_from else ""
            residence = f", wohnhaft in {o.city_of_residence}" if o.city_of_residence else ""
            lines.append(f"  - {o.name}: {o.role}{detail}{date}{residence}")
    else:
        lines.append("Keine aktuellen Vertretungsberechtigten verfuegbar.")
        if "bundesAPI" in officers.data_source:
            lines.append("  Hinweis: Detaillierte Personeninformationen erfordern einen handelsregister.ai API-Key.")

    if include_historical and officers.past_officers:
        lines.append("\nEhemalige Vertretungsberechtigte:")
        for o in officers.past_officers:
            period = ""
            if o.date_from and o.date_to:
                period = f" ({o.date_from} bis {o.date_to})"
            elif o.date_from:
                period = f" (ab {o.date_from})"
            lines.append(f"  - {o.name}: {o.role}{period}")

    if include_shareholders and officers.shareholders:
        lines.append("\nGesellschafter:")
        for s in officers.shareholders:
            share = ""
            if s.share_amount:
                share = f" - Anteil: {s.share_amount}"
            elif s.share_percentage is not None:
                share = f" - Anteil: {s.share_percentage}%"
            s_type = f" ({s.shareholder_type})" if s.shareholder_type else ""
            lines.append(f"  - {s.name}{s_type}{share}")

    lines.append(f"\nDatenquelle: {officers.data_source}")
    return "\n".join(lines)


@mcp.tool()
async def get_jahresabschluss(
    entity_id: str | None = None,
    company_name: str | None = None,
    year: int | None = None,
) -> str:
    """Ruft Jahresabschluesse (Bilanz und GuV) eines Unternehmens ab.

    Zeigt die Bilanz (Aktiva/Passiva) und Gewinn- und Verlustrechnung
    fuer verfuegbare Geschaeftsjahre. Daten stammen aus dem Bundesanzeiger
    (via OpenRegister.de).

    Args:
        entity_id: ID aus Suchergebnis (bevorzugt).
        company_name: Firmenname (Alternative, wenn keine entity_id vorhanden).
        year: Optional - Bestimmtes Geschaeftsjahr (z.B. 2023). Ohne Angabe werden alle verfuegbaren Jahre angezeigt.
    """
    if not entity_id and not company_name:
        return "Fehler: entity_id oder company_name erforderlich."

    try:
        financials = await registry.get_financials(
            entity_id=entity_id,
            query=company_name,
            year=year,
        )
    except CompanyNotFoundError as e:
        return f"Nicht gefunden: {e.message_de}"
    except DataSourceUnavailableError as e:
        return f"Fehler: {e.message_de}"

    if not financials.reports:
        year_hint = f" fuer {year}" if year else ""
        return f"Keine Jahresabschluesse{year_hint} fuer '{company_name or entity_id}' verfuegbar."

    lines = [f"=== Jahresabschluesse: {financials.company_name} ===\n"]

    if financials.available_years:
        lines.append(f"Verfuegbare Jahre: {', '.join(financials.available_years)}\n")

    for report in financials.reports:
        year_label = report.fiscal_year_end[:4] if report.fiscal_year_end else "k.A."
        period = ""
        if report.fiscal_year_start:
            period = f" ({report.fiscal_year_start} bis {report.fiscal_year_end})"
        consolidated = " (Konzernabschluss)" if report.consolidated else ""
        lines.append(f"--- Geschaeftsjahr {year_label}{period}{consolidated} ---\n")

        if report.bilanz:
            if report.bilanz.aktiva:
                lines.append("AKTIVA:")
                lines.extend(_format_line_items(report.bilanz.aktiva, indent=1))
                lines.append("")

            if report.bilanz.passiva:
                lines.append("PASSIVA:")
                lines.extend(_format_line_items(report.bilanz.passiva, indent=1))
                lines.append("")

        if report.guv and report.guv.items:
            lines.append("GEWINN- UND VERLUSTRECHNUNG:")
            lines.extend(_format_line_items(report.guv.items, indent=1))
            lines.append("")

    lines.append(f"Datenquelle: {financials.data_source}")
    return "\n".join(lines)


def _format_line_items(items: list, indent: int = 0) -> list[str]:
    """Recursively format hierarchical financial line items for text display."""
    lines: list[str] = []
    prefix = "  " * indent
    for item in items:
        value_str = ""
        if item.value is not None:
            value_str = f"{item.value:>14,.2f} EUR"
            if item.previous_value is not None:
                value_str += f"  (Vorjahr: {item.previous_value:>14,.2f} EUR)"

        lines.append(f"{prefix}{item.label}: {value_str}")

        if item.children:
            lines.extend(_format_line_items(item.children, indent=indent + 1))
    return lines


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
