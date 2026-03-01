"""Pydantic models for Jahresabschluesse (annual financial statements)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class FinancialLineItem(BaseModel):
    """A single line item in a financial statement (e.g., Anlagevermoegen, Umsatzerloese).

    Hierarchical: items can have children for sub-categories.
    Values are in EUR (float), converted from cents at the mapping layer.
    """

    name: str
    label: str
    value: float | None = None
    previous_value: float | None = None
    children: list[FinancialLineItem] = Field(default_factory=list)


class Bilanz(BaseModel):
    """Balance sheet (Bilanz) for a single financial year."""

    aktiva: list[FinancialLineItem] = Field(default_factory=list)
    passiva: list[FinancialLineItem] = Field(default_factory=list)


class GuV(BaseModel):
    """Profit and loss statement (Gewinn- und Verlustrechnung)."""

    items: list[FinancialLineItem] = Field(default_factory=list)


class Jahresabschluss(BaseModel):
    """A single annual financial statement (one fiscal year)."""

    report_id: str | None = None
    fiscal_year_start: str | None = None
    fiscal_year_end: str
    consolidated: bool = False
    bilanz: Bilanz | None = None
    guv: GuV | None = None


class CompanyFinancials(BaseModel):
    """Complete financial data for a company across available years."""

    company_name: str
    entity_id: str | None = None
    reports: list[Jahresabschluss] = Field(default_factory=list)
    available_years: list[str] = Field(default_factory=list)
    data_source: str = ""
    retrieved_at: str = Field(default_factory=lambda: datetime.now().isoformat())
