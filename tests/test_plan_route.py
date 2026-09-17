"""Routing of search results to a download route, and the flow's retry guard."""

from unittest.mock import MagicMock, patch

import requests

from run_search_and_extract import oa_pdf_urls, plan_route

KEYS = {"elsevier": "e-key", "wiley": "w-key", "springer": None}


def _paper(doi, provider="openalex", **extra):
    return {"doi": doi, "title": "t", "search_provider": provider, **extra}


class TestOpenAlexRouting:
    def test_wiley_doi_uses_tdm_pipeline_when_key_present(self):
        decision = plan_route(_paper("10.1002/aenm.71566",
                                     oa_url="https://onlinelibrary.wiley.com/doi/pdfdirect/x"), KEYS)
        assert decision["action"] == "extract"
        assert decision["provider"] == "wiley"
        assert decision["oa_url"] is None
        assert "blocks direct downloads" in decision["reason"]

    def test_elsevier_doi_uses_api_pipeline(self):
        decision = plan_route(_paper("10.1016/j.jpowsour.2026.241452",
                                     oa_url="https://doi.org/10.1016/j.jpowsour.2026.241452"), KEYS)
        assert decision["provider"] == "elsevier"
        assert decision["action"] == "extract"

    def test_springer_downloads_directly_even_with_a_key(self):
        keys = dict(KEYS, springer="s-key")
        decision = plan_route(_paper("10.1007/s40820-026-0001",
                                     oa_url="https://link.springer.com/content/pdf/x.pdf"), keys)
        assert decision["provider"] == "openalex"
        assert decision["oa_url"] == ["https://link.springer.com/content/pdf/x.pdf"]

    def test_api_publisher_without_key_falls_back_to_oa_urls(self):
        decision = plan_route(_paper("10.1002/x", oa_url="https://repo.example/x.pdf"),
                              dict(KEYS, wiley=None))
        assert decision["provider"] == "openalex"
        assert decision["oa_url"] == ["https://repo.example/x.pdf"]

    @patch("run_search_and_extract.resolve_provider", return_value=None)
    def test_other_publisher_gets_every_oa_location(self, _resolve):
        decision = plan_route(_paper(
            "10.20517/energyz.2026.17",
            oa_url="https://f.oaes.cc/a.pdf",
            oa_urls="https://f.oaes.cc/a.pdf | https://doi.org/10.20517/energyz.2026.17 | "
                    "https://repo.example/a.pdf"), KEYS)
        assert decision["provider"] == "openalex"
        assert decision["oa_url"] == ["https://f.oaes.cc/a.pdf", "https://repo.example/a.pdf"]

    @patch("run_search_and_extract.resolve_provider", return_value=None)
    def test_landing_page_only_is_skipped(self, _resolve):
        decision = plan_route(_paper("10.9999/x", oa_url="https://doi.org/10.9999/x",
                                     oa_urls="https://doi.org/10.9999/x"), KEYS)
        assert decision == {"action": "skip", "provider": "unknown", "oa_url": None,
                            "status": "skipped_no_oa_url", "record": True,
                            "reason": "no direct OA PDF URL available"}

    def test_api_publisher_without_key_or_oa_url_stays_eligible(self):
        decision = plan_route(_paper("10.1002/x", oa_url=None), dict(KEYS, wiley=None))
        assert decision["action"] == "skip"
        assert decision["status"] == "skipped_no_key"
        assert decision["record"] is False


class TestCrossrefRouting:
    """Crossref hits follow the same rules — they get OA locations from Unpaywall too."""

    def test_wiley_with_key_uses_api(self):
        decision = plan_route(_paper("10.1002/x", provider="crossref",
                                     oa_url="https://onlinelibrary.wiley.com/doi/pdf/x"), KEYS)
        assert decision["provider"] == "wiley" and decision["action"] == "extract"

    def test_springer_with_oa_url_downloads_directly(self):
        decision = plan_route(_paper("10.1007/x", provider="crossref",
                                     oa_urls="https://link.springer.com/content/pdf/x.pdf"),
                              dict(KEYS, springer="s-key"))
        assert decision["provider"] == "openalex"
        assert decision["oa_url"] == ["https://link.springer.com/content/pdf/x.pdf"]

    def test_springer_without_oa_url_is_skipped_not_sent_to_api(self):
        decision = plan_route(_paper("10.1007/x", provider="crossref"), dict(KEYS, springer="s-key"))
        assert decision == {"action": "skip", "provider": "springer", "oa_url": None,
                            "status": "skipped_no_oa_url", "record": True,
                            "reason": "no direct OA PDF URL available"}

    @patch("run_search_and_extract.resolve_provider", return_value=None)
    def test_other_publisher_with_oa_url_downloads_directly(self, _resolve):
        decision = plan_route(_paper("10.1039/x", provider="crossref",
                                     oa_urls="https://pubs.rsc.org/en/content/articlepdf/x"), KEYS)
        assert decision["action"] == "extract" and decision["provider"] == "openalex"

    @patch("run_search_and_extract.resolve_provider", return_value=None)
    def test_other_publisher_without_oa_url_is_skipped(self, _resolve):
        decision = plan_route(_paper("10.1039/x", provider="crossref"), KEYS)
        assert decision["status"] == "skipped_no_oa_url" and decision["provider"] == "unknown"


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
        from crawling.wiley_download import WileyDownloadError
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
