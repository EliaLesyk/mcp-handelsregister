class HandelsregisterError(Exception):
    """Basisklasse fuer alle Handelsregister-Fehler."""

    def __init__(self, message: str, message_de: str | None = None):
        self.message_de = message_de or message
        super().__init__(message)


class AuthenticationError(HandelsregisterError):
    """API-Schluessel ungueltig oder fehlend."""

    def __init__(self, message: str = "Authentication failed"):
        super().__init__(
            message,
            message_de="API-Schluessel ungueltig. Bitte HR_API_KEY pruefen.",
        )


class CreditExhaustedError(HandelsregisterError):
    """Keine API-Credits mehr verfuegbar."""

    def __init__(self, message: str = "Credits exhausted"):
        super().__init__(
            message,
            message_de="Keine API-Credits mehr verfuegbar. Bitte Kontingent bei handelsregister.ai pruefen.",
        )


class CompanyNotFoundError(HandelsregisterError):
    """Kein Unternehmen mit diesen Suchkriterien gefunden."""

    def __init__(self, query: str = ""):
        msg = f"No company found for query: {query}" if query else "No company found"
        super().__init__(
            msg,
            message_de=f"Kein Unternehmen gefunden fuer: {query}" if query else "Kein Unternehmen gefunden.",
        )


class RateLimitError(HandelsregisterError):
    """Rate-Limit ueberschritten."""

    def __init__(self, message: str = "Rate limit exceeded"):
        super().__init__(
            message,
            message_de="Rate-Limit ueberschritten (max. 60 Anfragen/Stunde). Bitte spaeter erneut versuchen.",
        )


class DataSourceUnavailableError(HandelsregisterError):
    """Keine Datenquelle verfuegbar."""

    def __init__(self, message: str = "No data source available"):
        super().__init__(
            message,
            message_de="Keine Datenquelle erreichbar. Bitte spaeter erneut versuchen.",
        )
