from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from .officers import Officer, Shareholder


class Address(BaseModel):
    street: str | None = None
    postal_code: str | None = None
    city: str | None = None
    country: str = "Deutschland"
    formatted: str | None = None


class ShareCapital(BaseModel):
    amount: str | None = None
    currency: str = "EUR"
    type: str | None = None  # Stammkapital / Grundkapital


class Registration(BaseModel):
    court: str | None = None
    number: str | None = None
    type: str | None = None  # HRA, HRB, GnR, PR, VR
    date: str | None = None


class CompanySearchResult(BaseModel):
    entity_id: str
    name: str
    legal_form: str | None = None
    registration_court: str | None = None
    registration_number: str | None = None
    registration_type: str | None = None
    city: str | None = None
    postal_code: str | None = None
    status: str | None = None
    data_source: str = ""


class CompanyDetails(BaseModel):
    entity_id: str | None = None
    name: str
    legal_form: str | None = None
    status: str | None = None
    is_active: bool | None = None
    registration: Registration | None = None
    address: Address | None = None
    purpose: str | None = None
    share_capital: ShareCapital | None = None
    current_officers: list[Officer] = Field(default_factory=list)
    current_shareholders: list[Shareholder] = Field(default_factory=list)
    data_source: str = ""
    retrieved_at: str = Field(default_factory=lambda: datetime.now().isoformat())


class AuszugSection(BaseModel):
    number: str
    title: str
    content: str


class HandelsregisterAuszug(BaseModel):
    company_name: str
    registration_court: str | None = None
    registration_number: str | None = None
    document_type: str = "AD"
    auszug_text: str
    sections: list[AuszugSection] = Field(default_factory=list)
    retrieved_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    data_source: str = ""
    pdf_available: bool = False
