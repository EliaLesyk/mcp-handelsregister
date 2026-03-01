from pydantic import BaseModel


class SearchFilters(BaseModel):
    city: str | None = None
    postal_code: str | None = None
    legal_form: str | None = None
    register_type: str | None = None
    register_court: str | None = None
