"""Formatting helpers for HR-Auszug text output."""


def format_currency(amount: str | None, currency: str = "EUR") -> str:
    if not amount:
        return "k.A."
    return f"{amount} {currency}"


def format_registration(court: str | None, reg_type: str | None, number: str | None) -> str:
    parts = [p for p in [court, reg_type, number] if p]
    return " ".join(parts) if parts else "k.A."
