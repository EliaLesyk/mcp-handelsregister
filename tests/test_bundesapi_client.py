import pytest

from mcp_handelsregister.clients.bundesapi_client import BundesAPIClient, RateLimiter
from mcp_handelsregister.utils.errors import RateLimitError


# ---------------------------------------------------------------------------
# Realistic HTML fixtures matching handelsregister.de PrimeFaces output
# ---------------------------------------------------------------------------

RESULTS_HTML = """
<html><body>
<form id="ergebnissForm">
<!-- Company 0: main result -->
<table id="ergebnissForm:selectedSuchErgebnisFormTable:0:j_idt213"
       class="ui-panelgrid ui-widget" role="grid">
  <tbody>
    <tr class="ui-widget-content" role="row">
      <td role="gridcell" class="ui-panelgrid-cell">
        BayernAmtsgericht M\u00fcnchen HRB 123456
      </td>
    </tr>
    <tr class="ui-widget-content" role="row">
      <td role="gridcell" class="ui-panelgrid-cell">Test GmbH</td>
      <td role="gridcell" class="ui-panelgrid-cell">M\u00fcnchen</td>
      <td role="gridcell" class="ui-panelgrid-cell">aktuell</td>
      <td role="gridcell" class="ui-panelgrid-cell">ADCDHDDKUTV\u00d6SI</td>
    </tr>
  </tbody>
</table>
<!-- Company 0: history header (should be skipped) -->
<table id="ergebnissForm:selectedSuchErgebnisFormTable:0:j_idt247"
       class="ui-panelgrid ui-widget" role="grid">
  <tbody>
    <tr><td>Historie</td></tr>
  </tbody>
</table>
<!-- Company 0: history entries (should be skipped) -->
<table id="ergebnissForm:selectedSuchErgebnisFormTable:0:j_idt251"
       class="ui-panelgrid ui-widget" role="grid">
  <tbody>
    <tr><td>1.) Old Name GmbH</td><td>1.) M\u00fcnchen</td><td></td></tr>
    <tr><td>2.) Older Name GmbH</td><td>2.) M\u00fcnchen</td><td></td></tr>
  </tbody>
</table>
<!-- Company 1: main result -->
<table id="ergebnissForm:selectedSuchErgebnisFormTable:1:j_idt213"
       class="ui-panelgrid ui-widget" role="grid">
  <tbody>
    <tr class="ui-widget-content" role="row">
      <td role="gridcell" class="ui-panelgrid-cell">
        BerlinAmtsgericht Charlottenburg (Berlin) HRB 789012 B
      </td>
    </tr>
    <tr class="ui-widget-content" role="row">
      <td role="gridcell" class="ui-panelgrid-cell">Beispiel AG</td>
      <td role="gridcell" class="ui-panelgrid-cell">Berlin</td>
      <td role="gridcell" class="ui-panelgrid-cell">aktuell</td>
      <td role="gridcell" class="ui-panelgrid-cell">ADCDHDDKUTV\u00d6SI</td>
    </tr>
  </tbody>
</table>
</form>
</body></html>
"""

RESULTS_HTML_WITH_HISTORY = """
<html><body>
<form id="ergebnissForm">
<table id="ergebnissForm:selectedSuchErgebnisFormTable:0:j_idt213"
       class="ui-panelgrid ui-widget" role="grid">
  <tbody>
    <tr class="ui-widget-content" role="row">
      <td role="gridcell">BayernAmtsgericht M\u00fcnchen HRB 6684</td>
    </tr>
    <tr class="ui-widget-content" role="row">
      <td role="gridcell">Siemens Aktiengesellschaft</td>
      <td role="gridcell">M\u00fcnchen</td>
      <td role="gridcell">aktuell</td>
      <td role="gridcell">ADCDHDDKUTV\u00d6SI</td>
    </tr>
    <tr class="ui-widget-content" role="row">
      <td role="gridcell" colspan="4">Historische Eintragung: ...</td>
    </tr>
  </tbody>
</table>
</form>
</body></html>
"""

EMPTY_RESULTS_HTML = """
<html><body>
<form id="ergebnissForm">
  <span class="ui-messages-info-summary">Keine Ergebnisse gefunden.</span>
</form>
</body></html>
"""

# JSF page with naviForm containing a ViewState
WELCOME_HTML = """
<html><body>
<form id="naviForm" name="naviForm" action="/rp_web/welcome.xhtml" method="post">
  <input type="hidden" name="javax.faces.ViewState" value="NAVI_VIEW_STATE_123" />
  <a id="naviForm:normaleSucheLink" href="#">Normale Suche</a>
</form>
<form id="otherForm">
  <input type="hidden" name="javax.faces.ViewState" value="OTHER_VIEW_STATE" />
</form>
</body></html>
"""

SEARCH_PAGE_HTML = """
<html><body>
<form id="naviForm">
  <input type="hidden" name="javax.faces.ViewState" value="NAVI_VS_2" />
</form>
<form id="form" name="form" action="/rp_web/normalesuche/welcome.xhtml" method="post">
  <input type="text" id="form:schlagwoerter" name="form:schlagwoerter" />
  <input type="hidden" name="javax.faces.ViewState" value="SEARCH_VIEW_STATE_456" />
</form>
</body></html>
"""


# ---------------------------------------------------------------------------
# RateLimiter tests
# ---------------------------------------------------------------------------

class TestRateLimiter:
    def test_allows_within_limit(self):
        limiter = RateLimiter(max_calls=3, period=3600)
        assert limiter.acquire() is True
        assert limiter.acquire() is True
        assert limiter.acquire() is True

    def test_blocks_over_limit(self):
        limiter = RateLimiter(max_calls=2, period=3600)
        assert limiter.acquire() is True
        assert limiter.acquire() is True
        assert limiter.acquire() is False


# ---------------------------------------------------------------------------
# Availability
# ---------------------------------------------------------------------------

class TestBundesAPIClientAvailability:
    def test_always_available(self):
        client = BundesAPIClient()
        assert client.is_available() is True


# ---------------------------------------------------------------------------
# ViewState extraction
# ---------------------------------------------------------------------------

class TestViewStateExtraction:
    def test_extracts_viewstate_from_naviform(self):
        result = BundesAPIClient._extract_viewstate(WELCOME_HTML, "naviForm")
        assert result == "NAVI_VIEW_STATE_123"

    def test_extracts_viewstate_from_search_form(self):
        result = BundesAPIClient._extract_viewstate(SEARCH_PAGE_HTML, "form")
        assert result == "SEARCH_VIEW_STATE_456"

    def test_returns_none_for_missing_form(self):
        result = BundesAPIClient._extract_viewstate(WELCOME_HTML, "nonexistent")
        assert result is None

    def test_does_not_mix_up_forms(self):
        """Ensure naviForm ViewState != otherForm ViewState."""
        navi_vs = BundesAPIClient._extract_viewstate(WELCOME_HTML, "naviForm")
        other_vs = BundesAPIClient._extract_viewstate(WELCOME_HTML, "otherForm")
        assert navi_vs == "NAVI_VIEW_STATE_123"
        assert other_vs == "OTHER_VIEW_STATE"
        assert navi_vs != other_vs


# ---------------------------------------------------------------------------
# Registration text parsing
# ---------------------------------------------------------------------------

class TestRegistrationTextParsing:
    def test_standard_format(self):
        result = BundesAPIClient._parse_registration_text(
            "BayernAmtsgericht München HRB 6684"
        )
        assert result["court"] == "Amtsgericht München"
        assert result["register_type"] == "HRB"
        assert result["register_number"] == "6684"

    def test_berlin_format_with_suffix(self):
        result = BundesAPIClient._parse_registration_text(
            "BerlinAmtsgericht Charlottenburg (Berlin) HRB 12345 B"
        )
        assert result["court"] == "Amtsgericht Charlottenburg (Berlin)"
        assert result["register_type"] == "HRB"
        assert result["register_number"] == "12345 B"

    def test_hra_type(self):
        result = BundesAPIClient._parse_registration_text(
            "NordrheinWestfalenAmtsgericht Düsseldorf HRA 9999"
        )
        assert result["court"] == "Amtsgericht Düsseldorf"
        assert result["register_type"] == "HRA"
        assert result["register_number"] == "9999"

    def test_gnr_type(self):
        result = BundesAPIClient._parse_registration_text(
            "HessenAmtsgericht Frankfurt am Main GnR 500"
        )
        assert result["court"] == "Amtsgericht Frankfurt am Main"
        assert result["register_type"] == "GnR"
        assert result["register_number"] == "500"

    def test_empty_string(self):
        result = BundesAPIClient._parse_registration_text("")
        assert result == {}


# ---------------------------------------------------------------------------
# Search result HTML parsing
# ---------------------------------------------------------------------------

class TestSearchResultsParsing:
    def test_parse_empty_html(self):
        client = BundesAPIClient()
        results = client._parse_search_results("<html><body>Keine Ergebnisse</body></html>")
        assert results == []

    def test_parse_empty_results_page(self):
        client = BundesAPIClient()
        results = client._parse_search_results(EMPTY_RESULTS_HTML)
        assert results == []

    def test_parse_two_results(self):
        client = BundesAPIClient()
        results = client._parse_search_results(RESULTS_HTML)
        assert len(results) == 2

        assert results[0]["name"] == "Test GmbH"
        assert results[0]["city"] == "München"
        assert results[0]["status"] == "aktuell"
        assert results[0]["court"] == "Amtsgericht München"
        assert results[0]["register_type"] == "HRB"
        assert results[0]["register_number"] == "123456"

        assert results[1]["name"] == "Beispiel AG"
        assert results[1]["city"] == "Berlin"
        assert results[1]["court"] == "Amtsgericht Charlottenburg (Berlin)"
        assert results[1]["register_type"] == "HRB"
        assert results[1]["register_number"] == "789012 B"

    def test_parse_result_with_history_rows(self):
        """History rows (row 2+) should be ignored, only row 0+1 matter."""
        client = BundesAPIClient()
        results = client._parse_search_results(RESULTS_HTML_WITH_HISTORY)
        assert len(results) == 1
        assert results[0]["name"] == "Siemens Aktiengesellschaft"
        assert results[0]["register_number"] == "6684"

    def test_no_matching_tables(self):
        """HTML with tables that don't have the expected id pattern."""
        html = """
        <html><body>
        <table id="someOtherTable"><tr><td>data</td></tr></table>
        </body></html>
        """
        client = BundesAPIClient()
        results = client._parse_search_results(html)
        assert results == []
