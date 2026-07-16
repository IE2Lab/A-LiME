import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


# Keep these unit tests runnable in a minimal Python environment. The real
# project dependencies are used when installed; otherwise only the interfaces
# needed while importing oa_pipeline are stubbed.
try:
    import requests  # noqa: F401
except ImportError:
    requests_stub = types.ModuleType("requests")

    class RequestException(Exception):
        pass

    requests_stub.RequestException = RequestException
    requests_stub.get = Mock()
    sys.modules["requests"] = requests_stub

try:
    import pandas  # noqa: F401
except ImportError:
    pandas_stub = types.ModuleType("pandas")
    pandas_stub.DataFrame = Mock()
    sys.modules["pandas"] = pandas_stub


SEARCH_PAPER_DIR = Path(__file__).parent
sys.path.insert(0, str(SEARCH_PAPER_DIR))
SPEC = importlib.util.spec_from_file_location(
    "oa_pipeline", SEARCH_PAPER_DIR / "oa_pipeline.py"
)
oa_pipeline = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(oa_pipeline)


class SearchProviderTests(unittest.TestCase):
    def setUp(self):
        self.openalex_work = {
            "display_name": "A useful paper",
            "publication_year": 2024,
            "doi": "https://doi.org/10.1234/example",
            "primary_location": {
                "source": {
                    "display_name": "Example Journal",
                    "host_organization_name": "Example Publisher",
                }
            },
            "authorships": [
                {"author": {"display_name": "Ada Lovelace"}},
                {"author": {"display_name": "Grace Hopper"}},
            ],
        }

    @patch.object(oa_pipeline, "_save_raw_json")
    @patch.object(oa_pipeline.requests, "get")
    def test_openalex_search_normalizes_results(self, mock_get, _mock_save):
        response = Mock()
        response.json.return_value = {"results": [self.openalex_work]}
        response.raise_for_status.return_value = None
        mock_get.return_value = response

        with patch.object(oa_pipeline, "ROWS_PER_TOPIC", 10), patch.object(
            oa_pipeline, "JOURNALS", None
        ):
            results = oa_pipeline.search_papers("batteries", provider="openalex")

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["doi"], "10.1234/example")
        self.assertEqual(results[0]["search_provider"], "openalex")
        self.assertEqual(results[0]["journal"], "Example Journal")
        self.assertEqual(results[0]["authors"], "Ada Lovelace; Grace Hopper")
        params = mock_get.call_args.kwargs["params"]
        self.assertEqual(params["search"], "batteries")
        self.assertIn("publication_year:2020-2026", params["filter"])
        self.assertIn("has_doi:true", params["filter"])

    @patch.object(oa_pipeline, "_save_raw_json")
    @patch.object(oa_pipeline.requests, "get")
    def test_openalex_search_paginates(self, mock_get, _mock_save):
        first_page = Mock()
        first_page.json.return_value = {"results": [self.openalex_work] * 100}
        first_page.raise_for_status.return_value = None
        second_page = Mock()
        second_page.json.return_value = {"results": [self.openalex_work] * 20}
        second_page.raise_for_status.return_value = None
        mock_get.side_effect = [first_page, second_page]

        with patch.object(oa_pipeline, "ROWS_PER_TOPIC", 120), patch.object(
            oa_pipeline, "JOURNALS", None
        ):
            results = oa_pipeline.search_openalex("batteries")

        self.assertEqual(len(results), 120)
        self.assertEqual(mock_get.call_count, 2)
        self.assertEqual(mock_get.call_args_list[1].kwargs["params"]["page"], 2)
        self.assertEqual(mock_get.call_args_list[1].kwargs["params"]["per_page"], 20)

    def test_unknown_provider_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsupported search provider"):
            oa_pipeline.search_papers("batteries", provider="unknown")

    @patch.object(oa_pipeline.requests, "get")
    def test_unpaywall_prefers_direct_pdf_url(self, mock_get):
        response = Mock(status_code=200)
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "is_oa": True,
            "oa_status": "green",
            "best_oa_location": {
                "url_for_pdf": "https://example.org/paper.pdf",
                "url": "https://example.org/landing",
            },
        }
        mock_get.return_value = response

        is_oa, status, url = oa_pipeline.check_unpaywall("10.1234/example")

        self.assertTrue(is_oa)
        self.assertEqual(status, "green")
        self.assertEqual(url, "https://example.org/paper.pdf")


if __name__ == "__main__":
    unittest.main()
