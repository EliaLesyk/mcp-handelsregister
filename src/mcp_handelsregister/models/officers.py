from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class Officer(BaseModel):
    name: str
    role: str  # Geschaeftsfuehrer, Vorstand, Prokurist
    role_detail: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    birth_date: str | None = None
    city_of_residence: str | None = None
    is_current: bool = True


class Shareholder(BaseModel):
    name: str
    share_amount: str | None = None
    share_percentage: float | None = None
    share_type: str | None = None
    shareholder_type: str | None = None  # natuerliche Person / juristische Person


class CompanyOfficers(BaseModel):
    company_name: str
    entity_id: str | None = None
    current_officers: list[Officer] = Field(default_factory=list)
    past_officers: list[Officer] = Field(default_factory=list)
    shareholders: list[Shareholder] = Field(default_factory=list)
    data_source: str = ""
    retrieved_at: str = Field(default_factory=lambda: datetime.now().isoformat())
