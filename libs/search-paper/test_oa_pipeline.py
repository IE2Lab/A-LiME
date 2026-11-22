import importlib.util
import json
import os
import sys
import tempfile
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
    def test_location_metadata_preserves_publisher_and_repository(self):
        work = {"primary_location": {"landing_page_url": "https://publisher.example/a", "version": "publishedVersion"},
                "best_oa_location": {"landing_page_url": "https://repo.example/a", "pdf_url": "https://repo.example/a.pdf",
                                     "version": "acceptedVersion", "is_oa": True}}
        locations = oa_pipeline._article_locations(work, "openalex")
        self.assertEqual(locations[0]["landing_page_url"], "https://publisher.example/a")
        self.assertEqual(locations[1]["version"], "acceptedVersion")
        self.assertEqual(json.loads(json.dumps(locations)), locations)

    @patch.object(oa_pipeline.requests, "get")
    def test_unpaywall_locations_keep_four_tuple_contract(self, get):
        get.return_value.status_code = 200
        get.return_value.json.return_value = {"is_oa": True, "oa_status": "gold", "best_oa_location": {
            "url_for_pdf": "https://pub.example/a.pdf", "url_for_landing_page": "https://pub.example/a",
            "license": "cc-by", "version": "publishedVersion"}}
        result = oa_pipeline.check_unpaywall("10.1234/example")
        self.assertEqual(len(result), 4)
        self.assertEqual(result.locations[0]["landing_page_url"], "https://pub.example/a")
        with patch.object(oa_pipeline, "check_unpaywall", return_value=result), patch.object(oa_pipeline.time, "sleep"):
            papers = oa_pipeline.process_all_papers([{"doi": "10.1234/example"}])
        self.assertEqual(json.loads(papers[0]["article_locations"])[0]["license"], "cc-by")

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
            "abstract_inverted_index": {
                "electrolyte": [1], "A": [0], "for": [2], "batteries": [3],
            },
            "type": "article",
        }

    @patch.object(oa_pipeline, "_save_raw_json")
    @patch.object(oa_pipeline.requests, "get")
    def test_openalex_search_normalizes_results(self, mock_get, _mock_save):
        response = Mock()
        response.json.return_value = {"results": [self.openalex_work]}
        response.raise_for_status.return_value = None
        mock_get.return_value = response

        with patch.multiple(oa_pipeline, ROWS_PER_TOPIC=10, JOURNALS=None,
                            OPENALEX_SEARCH_FIELDS="all", SEARCH_MODE="backfill",
                            START_YEAR=2020, END_YEAR=2026):
            results = oa_pipeline.search_papers("batteries", provider="openalex")

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["doi"], "10.1234/example")
        self.assertEqual(results[0]["search_provider"], "openalex")
        self.assertEqual(results[0]["journal"], "Example Journal")
        self.assertEqual(results[0]["authors"], "Ada Lovelace; Grace Hopper")
        self.assertEqual(results[0]["abstract"], "A electrolyte for batteries")
        self.assertEqual(results[0]["type"], "article")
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

        is_oa, status, url, urls = oa_pipeline.check_unpaywall("10.1234/example")

        self.assertTrue(is_oa)
        self.assertEqual(status, "green")
        self.assertEqual(url, "https://example.org/paper.pdf")
        self.assertEqual(urls, ["https://example.org/paper.pdf", "https://example.org/landing"])

    def test_openalex_pdf_urls_are_collected(self):
        work = {
            "best_oa_location": {"pdf_url": "https://pub.example/best.pdf", "is_oa": True},
            "open_access": {"oa_url": "https://pub.example/best.pdf"},
            "locations": [
                {"is_oa": True, "pdf_url": "https://pub.example/best.pdf"},
                {"is_oa": True, "pdf_url": "https://repo.example/copy.pdf"},
                {"is_oa": False, "pdf_url": "https://closed.example/x.pdf"},
                {"is_oa": True, "pdf_url": None},
            ],
        }
        self.assertEqual(oa_pipeline._openalex_pdf_urls(work),
                         ["https://pub.example/best.pdf", "https://repo.example/copy.pdf"])
        self.assertEqual(oa_pipeline._openalex_pdf_urls({}), [])

    @patch.object(oa_pipeline, "check_unpaywall")
    def test_process_all_papers_merges_openalex_and_unpaywall_urls(self, mock_check):
        mock_check.return_value = (True, "gold", "https://unpaywall.example/a.pdf",
                                   ["https://unpaywall.example/a.pdf", "https://doi.org/10.1/a"])
        papers = [{"doi": "10.1/a",
                   "openalex_pdf_urls": "https://unpaywall.example/a.pdf | https://openalex.example/a.pdf"}]
        with patch.object(oa_pipeline, "REQUEST_DELAY", 0):
            oa_pipeline.process_all_papers(papers)

        self.assertEqual(papers[0]["oa_url"], "https://unpaywall.example/a.pdf")
        self.assertEqual(papers[0]["oa_urls"],
                         "https://unpaywall.example/a.pdf | https://doi.org/10.1/a | "
                         "https://openalex.example/a.pdf")

    @patch.object(oa_pipeline, "check_unpaywall")
    def test_openalex_pdf_url_fills_in_when_unpaywall_has_none(self, mock_check):
        mock_check.return_value = (True, "bronze", None, [])
        papers = [{"doi": "10.1/b", "openalex_pdf_urls": "https://openalex.example/b.pdf"}]
        with patch.object(oa_pipeline, "REQUEST_DELAY", 0):
            oa_pipeline.process_all_papers(papers)

        self.assertEqual(papers[0]["oa_url"], "https://openalex.example/b.pdf")
        self.assertEqual(papers[0]["oa_urls"], "https://openalex.example/b.pdf")

    def test_unpaywall_collects_every_oa_location(self):
        data = {
            "is_oa": True,
            "best_oa_location": {"url_for_pdf": None,
                                 "url": "https://doi.org/10.1/x", "host_type": "publisher"},
            "oa_locations": [
                {"url_for_pdf": None, "url": "https://doi.org/10.1/x", "host_type": "publisher"},
                {"url_for_pdf": "https://repo.example/x.pdf",
                 "url": "https://repo.example/x", "host_type": "repository"},
            ],
        }
        self.assertEqual(oa_pipeline._oa_pdf_locations(data),
                         ["https://repo.example/x.pdf", "https://doi.org/10.1/x",
                          "https://repo.example/x"])
        self.assertEqual(oa_pipeline._oa_pdf_locations({"is_oa": True}), [])


class AbstractTests(unittest.TestCase):
    def test_inverted_index_is_reordered(self):
        index = {"the": [0, 4], "cat": [1], "sat": [2], "on": [3], "mat": [5]}
        self.assertEqual(oa_pipeline._abstract_from_inverted_index(index),
                         "the cat sat on the mat")

    def test_inverted_index_missing_or_malformed(self):
        self.assertEqual(oa_pipeline._abstract_from_inverted_index(None), "")
        self.assertEqual(oa_pipeline._abstract_from_inverted_index({}), "")
        self.assertEqual(oa_pipeline._abstract_from_inverted_index("text"), "")
        self.assertEqual(oa_pipeline._abstract_from_inverted_index({"a": None}), "")

    def test_jats_markup_is_stripped(self):
        jats = "<jats:title>Abstract</jats:title><jats:p>We  report\n a <jats:italic>Li</jats:italic> anode.</jats:p>"
        self.assertEqual(oa_pipeline._strip_jats(jats), "Abstract We report a Li anode.")
        self.assertEqual(oa_pipeline._strip_jats(None), "")


class LongTopicTests(unittest.TestCase):
    def test_short_truncates_long_topics_only(self):
        self.assertEqual(oa_pipeline._short("batteries"), "batteries")
        long = "electrolyte AND " * 20
        self.assertEqual(len(oa_pipeline._short(long)), 80)
        self.assertTrue(oa_pipeline._short(long).endswith("…"))

    def test_raw_json_filename_is_bounded(self):
        long = 'electrolyte AND (battery OR "coin cell") ' * 30
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(oa_pipeline, "RAW_FOLDER", tmp):
            oa_pipeline._save_raw_json(long, "openalex", {"results": []})
            oa_pipeline._save_raw_json("ionic conductivity, liquid electrolyte", "openalex", {})
            names = sorted(os.listdir(tmp))

        self.assertEqual(len(names), 2)
        self.assertIn("ionic_conductivity_liquid_electrolyte_openalex.json", names)
        long_name = [n for n in names if n.startswith("electrolyte_AND")][0]
        self.assertLess(len(long_name), 90)
        self.assertRegex(long_name, r"_[0-9a-f]{8}_openalex\.json$")


class OpenAlexSearchFieldTests(unittest.TestCase):
    def test_title_and_abstract_mode_uses_search_filter(self):
        with patch.object(oa_pipeline, "OPENALEX_SEARCH_FIELDS", "title_and_abstract"), \
                patch.object(oa_pipeline, "OPENALEX_TITLE_TERMS", "electrolyte OR solvent"):
            params = oa_pipeline._openalex_search_params(
                'electrolyte AND (battery OR "coin cell")', "has_doi:true", "publication_date:desc")

        self.assertNotIn("search", params)
        self.assertEqual(
            params["filter"],
            'has_doi:true,title_and_abstract.search:electrolyte AND (battery OR "coin cell"),'
            'title.search:(electrolyte OR solvent)')
        self.assertEqual(params["sort"], "publication_date:desc")

    def test_title_and_abstract_mode_backfill_sorts_by_relevance(self):
        with patch.object(oa_pipeline, "OPENALEX_SEARCH_FIELDS", "title_and_abstract"), \
                patch.object(oa_pipeline, "OPENALEX_TITLE_TERMS", ""):
            params = oa_pipeline._openalex_search_params("batteries", "has_doi:true", None)

        self.assertEqual(params["filter"], "has_doi:true,title_and_abstract.search:batteries")
        self.assertEqual(params["sort"], "relevance_score:desc")

    def test_commas_in_topic_are_replaced(self):
        with patch.object(oa_pipeline, "OPENALEX_SEARCH_FIELDS", "title_and_abstract"), \
                patch.object(oa_pipeline, "OPENALEX_TITLE_TERMS", ""):
            params = oa_pipeline._openalex_search_params(
                "ionic conductivity, liquid electrolyte", "has_doi:true", None)

        self.assertEqual(params["filter"],
                         "has_doi:true,title_and_abstract.search:ionic conductivity  liquid electrolyte")

    def test_all_mode_uses_search_parameter(self):
        with patch.object(oa_pipeline, "OPENALEX_SEARCH_FIELDS", "all"), \
                patch.object(oa_pipeline, "OPENALEX_TITLE_TERMS", "electrolyte"):
            params = oa_pipeline._openalex_search_params("batteries", "has_doi:true", None)

        self.assertEqual(params["search"], "batteries")
        self.assertEqual(params["filter"], "has_doi:true")
        self.assertNotIn("sort", params)

    def test_unknown_mode_is_rejected(self):
        with patch.object(oa_pipeline, "OPENALEX_SEARCH_FIELDS", "fulltext"):
            with self.assertRaisesRegex(ValueError, "openalex_search_fields"):
                oa_pipeline._openalex_search_params("batteries", "has_doi:true", None)


class WorkTypeFilterTests(unittest.TestCase):
    def test_openalex_request_restricts_types(self):
        with patch.object(oa_pipeline, "WORK_TYPES", ["article", "preprint"]):
            filter_string, _sort, _note = oa_pipeline._openalex_query("backfill")
            self.assertIn("type:article|preprint", filter_string)
            filter_string, _sort, _note = oa_pipeline._openalex_query("incremental")
            self.assertIn("type:article|preprint", filter_string)

        with patch.object(oa_pipeline, "WORK_TYPES", []):
            filter_string, _sort, _note = oa_pipeline._openalex_query("backfill")
            self.assertNotIn("type:", filter_string)

    @patch.object(oa_pipeline, "_save_raw_json")
    @patch.object(oa_pipeline.requests, "get")
    def test_crossref_request_uses_equivalent_types(self, mock_get, _mock_save):
        response = Mock()
        response.json.return_value = {"message": {"items": []}}
        response.raise_for_status.return_value = None
        mock_get.return_value = response

        with patch.object(oa_pipeline, "WORK_TYPES",
                          ["article", "conference-paper", "preprint", "supplementary-materials"]), \
                patch.object(oa_pipeline, "SEARCH_MODE", "incremental"):
            oa_pipeline.search_crossref("batteries")

        filter_string = mock_get.call_args.kwargs["params"]["filter"]
        self.assertTrue(filter_string.startswith("from-pub-date:"))
        for crossref_type in ("journal-article", "proceedings-article",
                              "posted-content", "component"):
            self.assertIn(f"type:{crossref_type}", filter_string)

    def test_exclusion_by_type_uses_provider_vocabulary(self):
        with patch.object(oa_pipeline, "WORK_TYPES", ["article"]), \
                patch.object(oa_pipeline, "EXCLUDE_TITLE_PATTERN", None):
            self.assertIsNone(oa_pipeline.exclusion_reason(
                {"search_provider": "openalex", "type": "article", "title": "x"}))
            self.assertEqual(oa_pipeline.exclusion_reason(
                {"search_provider": "openalex", "type": "report", "title": "x"}), "type:report")
            self.assertIsNone(oa_pipeline.exclusion_reason(
                {"search_provider": "crossref", "type": "journal-article", "title": "x"}))
            self.assertEqual(oa_pipeline.exclusion_reason(
                {"search_provider": "crossref", "type": "book-chapter", "title": "x"}),
                "type:book-chapter")
            # An unknown type is not a reason to drop.
            self.assertIsNone(oa_pipeline.exclusion_reason(
                {"search_provider": "openalex", "type": "", "title": "x"}))

    def test_exclusion_by_title_pattern(self):
        import re

        pattern = re.compile(r"\b(reviews?|perspectives?|comment on)\b", re.IGNORECASE)
        with patch.object(oa_pipeline, "WORK_TYPES", []), \
                patch.object(oa_pipeline, "EXCLUDE_TITLE_PATTERN", pattern):
            self.assertEqual(oa_pipeline.exclusion_reason(
                {"title": "Metal-Air Batteries—A Review"}), "title:review")
            self.assertEqual(oa_pipeline.exclusion_reason(
                {"title": "Comment on 'Zinc anodes'"}), "title:comment on")
            self.assertIsNone(oa_pipeline.exclusion_reason(
                {"title": "Reviewing-free electrolyte for Li metal"}))  # no word boundary hit
            self.assertIsNone(oa_pipeline.exclusion_reason({"title": "Previewed anodes"}))

        with patch.object(oa_pipeline, "WORK_TYPES", []), \
                patch.object(oa_pipeline, "EXCLUDE_TITLE_PATTERN", None):
            self.assertIsNone(oa_pipeline.exclusion_reason({"title": "A Review"}))


class FilterSearchHitsTests(unittest.TestCase):
    def setUp(self):
        self.papers = [
            {"doi": "10.1/a", "search_provider": "openalex", "type": "article",
             "title": "Li metal electrolyte", "abstract": "cycling"},
            {"doi": "10.1/b", "search_provider": "openalex", "type": "article",
             "title": "Cement pore solution", "abstract": ""},
            {"doi": "10.1/c", "search_provider": "openalex", "type": "article",
             "title": "Zn anode additive", "abstract": "aqueous"},
            {"doi": "10.1/d", "search_provider": "openalex", "type": "report",
             "title": "Battery report", "abstract": ""},
            {"doi": "10.1/e", "search_provider": "openalex", "type": "article",
             "title": "Zinc batteries: a review", "abstract": ""},
        ]

    def _fake_filter(self, papers, threshold, chemistries):
        scores = {"10.1/a": 0.93, "10.1/b": 0.85, "10.1/c": 0.91}
        kept, dropped = [], []
        for p in papers:
            p["relevance_score"] = scores[p["doi"]]
            p["relevance_chemistry"] = "lithium-metal"
            (kept if p["relevance_score"] >= threshold else dropped).append(p)
        return kept, dropped

    def test_type_then_title_then_relevance_and_audit_csv(self):
        import re

        fake_module = types.SimpleNamespace(filter_relevant=Mock(side_effect=self._fake_filter))
        with tempfile.TemporaryDirectory() as tmp, \
                patch.dict(sys.modules, {"relevance": fake_module}), \
                patch.object(oa_pipeline, "PROCESSED_FOLDER", tmp), \
                patch.object(oa_pipeline, "WORK_TYPES", ["article"]), \
                patch.object(oa_pipeline, "EXCLUDE_TITLE_PATTERN", re.compile(r"\breview\b", re.I)), \
                patch.object(oa_pipeline, "RELEVANCE_FILTER", True), \
                patch.object(oa_pipeline, "RELEVANCE_THRESHOLD", 0.9), \
                patch.object(oa_pipeline, "RELEVANCE_CHEMISTRIES", ["lithium-metal"]):
            kept = oa_pipeline.filter_search_hits(self.papers)

            csv_path = os.path.join(tmp, oa_pipeline.OUTPUT_FILTER_CSV)
            self.assertTrue(os.path.exists(csv_path))
            with open(csv_path, encoding="utf-8") as f:
                csv_text = f.read()

        self.assertEqual([p["doi"] for p in kept], ["10.1/a", "10.1/c"])
        # Only the type/title survivors reach the model.
        scored = fake_module.filter_relevant.call_args.args[0]
        self.assertEqual([p["doi"] for p in scored], ["10.1/a", "10.1/b", "10.1/c"])
        fake_module.filter_relevant.assert_called_once_with(scored, 0.9, ["lithium-metal"])

        reasons = {p["doi"]: p["drop_reason"] for p in self.papers}
        self.assertEqual(reasons["10.1/a"], "")
        self.assertEqual(reasons["10.1/c"], "")
        self.assertEqual(reasons["10.1/d"], "type:report")
        self.assertEqual(reasons["10.1/e"], "title:review")
        self.assertEqual(reasons["10.1/b"], "relevance:0.850<0.90")
        for column in ("drop_reason", "relevance_score", "kept"):
            self.assertIn(column, csv_text)
        for doi in ("10.1/b", "10.1/d", "10.1/e"):
            self.assertIn(doi, csv_text)  # dropped papers are recorded too

    def test_relevance_off_still_applies_type_and_title(self):
        import re

        with tempfile.TemporaryDirectory() as tmp, \
                patch.dict(sys.modules, {"relevance": None}), \
                patch.object(oa_pipeline, "PROCESSED_FOLDER", tmp), \
                patch.object(oa_pipeline, "WORK_TYPES", ["article"]), \
                patch.object(oa_pipeline, "EXCLUDE_TITLE_PATTERN", re.compile(r"\breview\b", re.I)), \
                patch.object(oa_pipeline, "RELEVANCE_FILTER", False):
            kept = oa_pipeline.filter_search_hits(self.papers)

        self.assertEqual([p["doi"] for p in kept], ["10.1/a", "10.1/b", "10.1/c"])

    def test_empty_input_does_not_load_model_or_write(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.dict(sys.modules, {"relevance": None}), \
                patch.object(oa_pipeline, "PROCESSED_FOLDER", tmp):
            self.assertEqual(oa_pipeline.filter_search_hits([]), [])
            self.assertEqual(os.listdir(tmp), [])


if __name__ == "__main__":
    unittest.main()
