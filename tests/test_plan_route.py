"""Routing of search results to a download route, and the flow's retry guard."""

from unittest.mock import MagicMock, patch

import requests
import pytest

from run_search_and_extract import oa_pdf_urls, plan_route

KEYS = {"elsevier": "e-key", "wiley": "w-key", "springer": None}


def _paper(doi, provider="openalex", **extra):
    return {"doi": doi, "title": "t", "search_provider": provider, **extra}


class TestPublisherRouting:
    @pytest.mark.parametrize("doi,provider", [
        ("10.1002/x", "wiley"), ("10.1016/x", "elsevier"), ("10.1007/x", "springer")])
    def test_tdm_first_with_oa_candidates_retained(self, doi, provider):
        decision = plan_route(_paper(doi, oa_url="https://repo.example/x.pdf"),
                              {provider: "key"})
        assert decision["action"] == "extract"
        assert decision["provider"] == provider
        assert decision["oa_url"] == ["https://repo.example/x.pdf"]
        assert "OpenAlex fallback" in decision["reason"]

    def test_missing_key_and_search_urls_still_attempt_doi_lookup(self):
        decision = plan_route(_paper("10.1002/x"), {})
        assert decision["action"] == "extract"
        assert decision["provider"] == "wiley"
        assert decision["oa_url"] is None
        assert decision["record"] is True

    def test_springer_without_urls_still_attempts_acquisition(self):
        decision = plan_route(_paper("10.1007/x", provider="crossref"), {"springer": "key"})
        assert decision["action"] == "extract" and decision["provider"] == "springer"

    @patch("run_search_and_extract.resolve_provider", return_value=None)
    def test_other_publisher_looks_up_openalex_without_known_urls(self, _resolve):
        decision = plan_route(_paper("10.9999/x", oa_url="https://doi.org/10.9999/x"), {})
        assert decision["action"] == "extract" and decision["provider"] == "openalex"
        assert decision["oa_url"] is None

    @patch("run_search_and_extract.resolve_provider", return_value=None)
    def test_all_oa_candidates_are_retained(self, _resolve):
        decision = plan_route(_paper("10.9999/x", oa_url="https://a/x.pdf",
            oa_urls="https://b/x.pdf | https://doi.org/10.9999/x",
            openalex_pdf_urls="https://c/x.pdf"), {})
        assert decision["oa_url"] == ["https://b/x.pdf", "https://a/x.pdf", "https://c/x.pdf"]


class TestOaPdfUrls:
    def test_accepts_list_or_joined_string_and_drops_landing_pages(self):
        assert oa_pdf_urls({"oa_urls": ["https://a/x.pdf", "https://doi.org/1", "https://a/x.pdf"]}) \
            == ["https://a/x.pdf"]
        assert oa_pdf_urls({"oa_urls": "https://a/x.pdf | https://b/y.pdf"}) \
            == ["https://a/x.pdf", "https://b/y.pdf"]
        assert oa_pdf_urls({"oa_url": "https://a/x.pdf"}) == ["https://a/x.pdf"]
        assert oa_pdf_urls({"oa_url": None}) == []


class TestRetryGuard:
    def _state(self, exc):
        return MagicMock(data=exc)

    def test_permanent_http_errors_are_not_retried(self):
        from flows.alime_flow import _retry_unless_permanent

        for status in (401, 403, 404, 410):
            exc = requests.HTTPError("x", response=MagicMock(status_code=status))
            assert _retry_unless_permanent(None, None, self._state(exc)) is False

    def test_entitlement_and_tdm_access_denied_are_not_retried(self):
        from libs.crawling.wiley_download import WileyDownloadError
        from download_and_extract import EntitlementError
        from flows.alime_flow import _retry_unless_permanent

        assert _retry_unless_permanent(None, None, self._state(EntitlementError("meta only"))) is False
        assert _retry_unless_permanent(None, None, self._state(
            WileyDownloadError("status=Access Denied, comment=TDM access denied from IP 1.2.3.4"))) is False
        # Other Wiley failures may be transient.
        assert _retry_unless_permanent(None, None, self._state(
            WileyDownloadError("status=Error, comment=Service unavailable"))) is True

    def test_transient_errors_are_retried(self):
        from flows.alime_flow import _retry_unless_permanent

        for exc in (requests.HTTPError("x", response=MagicMock(status_code=503)),
                    requests.HTTPError("x", response=MagicMock(status_code=429)),
                    requests.ConnectionError("down"),
                    RuntimeError("something else")):
            assert _retry_unless_permanent(None, None, self._state(exc)) is True
