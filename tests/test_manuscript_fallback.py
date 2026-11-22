"""Offline regression tests for manuscript acquisition and all entry points."""
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

from libs.crawling import manuscript
from download_pdf import download_manuscript

DOIS = [('wiley', '10.1002/test'), ('elsevier', '10.1016/test'),
        ('springer', '10.1007/test')]
URL = 'https://repository.example/paper.pdf'
# conftest disables live lookups. Keep the real function for HTTP-mocked tests.
lookup_openalex = manuscript.openalex_pdf_urls
lookup_landing_pages = manuscript.landing_page_pdf_urls


@pytest.mark.parametrize('provider,doi', DOIS)
def test_successful_tdm_does_not_call_openalex(provider, doi, monkeypatch):
    lookup = Mock(side_effect=AssertionError('unnecessary OpenAlex request'))
    monkeypatch.setattr(manuscript, 'openalex_pdf_urls', lookup)
    publisher, oa = Mock(return_value='manuscript'), Mock()
    assert manuscript.acquire_manuscript(doi, {provider: 'key'}, provider=provider,
        publisher_download=publisher, openalex_download=oa) == (provider, 'manuscript')
    publisher.assert_called_once_with(provider, 'key')
    oa.assert_not_called()
    lookup.assert_not_called()


@pytest.mark.parametrize('provider,doi', DOIS)
@pytest.mark.parametrize('has_key', [True, False])
def test_failed_tdm_or_missing_key_looks_up_doi(provider, doi, has_key, monkeypatch):
    lookup = Mock(return_value=[URL])
    monkeypatch.setattr(manuscript, 'openalex_pdf_urls', lookup)
    publisher = Mock(side_effect=RuntimeError('403 Forbidden'))
    oa = Mock(return_value='pdf')
    actual, result = manuscript.acquire_manuscript(doi, {provider: 'key'} if has_key else {},
        provider=provider, publisher_download=publisher, openalex_download=oa)
    assert (actual, result) == ('openalex', 'pdf')
    assert publisher.call_count == int(has_key)
    lookup.assert_called_once_with(doi)
    oa.assert_called_once_with([URL])


def test_stale_search_urls_are_refreshed_without_retrying_duplicates(monkeypatch):
    old = 'https://publisher.example/blocked.pdf'
    lookup = Mock(return_value=[old, URL])
    monkeypatch.setattr(manuscript, 'openalex_pdf_urls', lookup)
    oa = Mock(side_effect=[requests.HTTPError('403'), 'pdf'])
    assert manuscript.acquire_manuscript('10.1002/test', {}, provider='wiley',
        oa_urls=[old], publisher_download=Mock(), openalex_download=oa) == ('openalex', 'pdf')
    assert oa.call_args_list[0].args == ([old],)
    assert oa.call_args_list[1].args == ([URL],)


def test_known_copy_avoids_unnecessary_lookup(monkeypatch):
    lookup = Mock()
    monkeypatch.setattr(manuscript, 'openalex_pdf_urls', lookup)
    result = manuscript.acquire_manuscript('10.1002/test', {}, provider='wiley',
        oa_urls=[URL], publisher_download=Mock(), openalex_download=Mock(return_value='pdf'))
    assert result == ('openalex', 'pdf')
    lookup.assert_not_called()


def test_no_available_copy_is_a_failure(monkeypatch):
    monkeypatch.setattr(manuscript, 'openalex_pdf_urls', lambda doi: [])
    with pytest.raises(manuscript.NoOpenAccessPDF):
        manuscript.acquire_manuscript('10.1002/test', {}, provider='wiley',
            publisher_download=Mock(), openalex_download=Mock())


def test_last_download_error_reaches_retry_layer(monkeypatch):
    monkeypatch.setattr(manuscript, 'openalex_pdf_urls', lambda doi: [URL])
    error = requests.ConnectionError('repository temporarily unavailable')
    with pytest.raises(requests.ConnectionError) as caught:
        manuscript.acquire_manuscript('10.1002/test', {'wiley': 'key'}, provider='wiley',
            publisher_download=Mock(side_effect=RuntimeError('TDM failed')),
            openalex_download=Mock(side_effect=error))
    assert caught.value is error


def test_lookup_uses_exact_doi_and_all_oa_copies(monkeypatch):
    response = Mock(status_code=200, ok=True)
    response.json.return_value = {'doi': 'https://doi.org/10.1002/test',
        'best_oa_location': {'pdf_url': URL, 'is_oa': True},
        'primary_location': {'pdf_url': 'https://publisher.example/closed.pdf', 'is_oa': False},
        'locations': [{'pdf_url': URL, 'is_oa': True},
                      {'pdf_url': 'https://repo2.example/paper.pdf', 'is_oa': True},
                      {'pdf_url': 'https://doi.org/10.1002/test', 'is_oa': True}]}
    get = Mock(return_value=response)
    monkeypatch.setattr(manuscript.requests, 'get', get)
    monkeypatch.setenv('OPENALEX_API_KEY', 'test-key')
    assert lookup_openalex('10.1002/test') == [URL, 'https://repo2.example/paper.pdf']
    assert get.call_args.args[0].endswith('10.1002%2Ftest')
    assert get.call_args.kwargs['params']['api_key'] == 'test-key'


def test_lookup_rejects_different_doi(monkeypatch):
    response = Mock(status_code=200, ok=True)
    response.json.return_value = {'doi': 'https://doi.org/10.1002/other'}
    monkeypatch.setattr(manuscript.requests, 'get', Mock(return_value=response))
    with pytest.raises(ValueError, match='different DOI'):
        lookup_openalex('10.1002/test')


@pytest.mark.parametrize('status', [403, 429, 503])
def test_lookup_http_failure_is_not_misreported_as_no_copy(status, monkeypatch):
    response = Mock(status_code=status, ok=False)
    monkeypatch.setattr(manuscript.requests, 'get', Mock(return_value=response))
    with pytest.raises(requests.HTTPError) as caught:
        lookup_openalex('10.1002/test')
    assert caught.value.response.status_code == status


@pytest.mark.parametrize('provider,doi', DOIS)
def test_download_only_fallback_saves_pdf(provider, doi, tmp_path, monkeypatch):
    monkeypatch.setattr(manuscript, 'openalex_pdf_urls', lambda doi: [URL])
    def fetch(url, path):
        assert url == URL
        path.write_bytes(b'%PDF-1.4\nTest manuscript')
    monkeypatch.setattr('download_pdf.fetch_pdf', fetch)
    result = download_manuscript(doi, {}, provider=provider, output_dir=tmp_path)
    assert result['provider'] == 'openalex' and result['format'] == 'pdf'
    assert Path(result['output_path']).read_bytes().startswith(b'%PDF')


@pytest.mark.parametrize('provider,doi', DOIS)
@pytest.mark.parametrize('has_key', [True, False])
def test_extraction_entry_point_uses_pdf_provider_after_fallback(provider, doi, has_key,
                                                               tmp_path, monkeypatch):
    import download_and_extract as pipeline
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(manuscript, 'openalex_pdf_urls', lambda doi: [URL])
    tdm = Mock(side_effect=RuntimeError('TDM refused access'))
    monkeypatch.setattr(pipeline, '_download_' + provider, tdm)
    oa = Mock(return_value=('main.pdf', tmp_path / 'openalex_LMB_image'))
    monkeypatch.setattr(pipeline, '_download_openalex', oa)
    extraction = Mock(return_value={'doi': doi, 'provider': 'openalex', 'status': 'extracted'})
    monkeypatch.setattr(pipeline, '_run_extraction_pipeline', extraction)
    result = pipeline.run_download_and_extraction(doi, {provider: 'key'} if has_key else {},
                                                 provider=provider)
    assert result['provider'] == 'openalex'
    assert extraction.call_args.args[1] == 'openalex'
    assert oa.call_args.args[1] == [URL]
    assert tdm.call_count == int(has_key)


def test_extraction_errors_do_not_redownload_via_openalex(tmp_path, monkeypatch):
    import download_and_extract as pipeline
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pipeline, '_download_wiley', Mock(return_value=('main.pdf', tmp_path)))
    oa = Mock()
    monkeypatch.setattr(pipeline, '_download_openalex', oa)
    monkeypatch.setattr(pipeline, '_run_extraction_pipeline', Mock(side_effect=RuntimeError('LLM failed')))
    with pytest.raises(RuntimeError, match='LLM failed'):
        pipeline.run_download_and_extraction('10.1002/test', {'wiley': 'key'}, provider='wiley')
    oa.assert_not_called()


def test_search_bridge_preserves_actual_download_provider(monkeypatch):
    import run_search_and_extract as search
    outcome = {'provider': 'openalex', 'status': 'extracted', 'output_path': '/tmp/main.json'}
    monkeypatch.setattr(search, 'run_download_and_extraction', Mock(return_value=outcome))
    paper = {'doi': '10.1002/test', 'oa_url': URL}
    result = search.extract_one(paper, {'wiley': 'key'})
    assert result['provider'] == 'openalex'
    assert search.run_download_and_extraction.call_args.kwargs['oa_url'] == [URL]


def test_flow_records_actual_download_provider(monkeypatch):
    from flows import alime_flow as flow
    outcome = {'doi': '10.1002/test', 'provider': 'openalex', 'status': 'extracted',
               'title': 'Main manuscript', 'output_path': '/tmp/main.json'}
    monkeypatch.setattr(flow, '_api_keys', lambda: {'wiley': 'key'})
    monkeypatch.setattr(flow, 'get_run_logger', Mock())
    store = Mock()
    monkeypatch.setattr(flow, 'Store', Mock(return_value=store))
    monkeypatch.setattr(flow, 'extract_one', Mock(return_value=outcome))
    assert flow.extract_paper_task.fn({'doi': '10.1002/test'}, None) == outcome
    assert store.record_attempt.call_args.kwargs['provider'] == 'openalex'


def test_flow_no_copy_is_permanent_but_network_errors_retry():
    from flows.alime_flow import _retry_unless_permanent
    assert not _retry_unless_permanent(None, None, Mock(data=manuscript.NoOpenAccessPDF('none')))
    assert _retry_unless_permanent(None, None, Mock(data=requests.ConnectionError('temporary')))


@pytest.mark.parametrize('provider,doi', DOIS)
def test_download_only_tdm_error_uses_openalex(provider, doi, tmp_path, monkeypatch):
    targets = {'wiley': 'libs.crawling.wiley_download.wiley_pdf_download',
               'elsevier': 'libs.crawling.elsevier_download.elsevier_text_download',
               'springer': 'libs.crawling.springer_download.springer_text_download'}
    tdm = Mock(side_effect=RuntimeError('TDM unavailable'))
    monkeypatch.setattr(targets[provider], tdm)
    monkeypatch.setattr(manuscript, 'openalex_pdf_urls', lambda doi: [URL])
    monkeypatch.setattr('download_pdf.fetch_pdf', lambda url, path: path.write_bytes(b'%PDF-1.4'))
    result = download_manuscript(doi, {provider: 'key'}, provider=provider, output_dir=tmp_path)
    assert result['provider'] == 'openalex'
    tdm.assert_called_once()


def test_transient_tdm_error_remains_retryable_without_oa_copy(monkeypatch):
    monkeypatch.setattr(manuscript, 'openalex_pdf_urls', lambda doi: [])
    error = requests.ConnectionError('publisher temporarily unavailable')
    with pytest.raises(requests.ConnectionError) as caught:
        manuscript.acquire_manuscript('10.1002/test', {'wiley': 'key'}, provider='wiley',
            publisher_download=Mock(side_effect=error), openalex_download=Mock())
    assert caught.value is error


def test_openalex_cli_accepts_doi_without_pdf_url(monkeypatch):
    import download_and_extract as pipeline
    monkeypatch.setattr('sys.argv', ['download_and_extract.py', '--doi', '10.1002/test',
                                    '--provider', 'openalex'])
    args = pipeline.parse_args()
    assert args.provider == 'openalex' and args.oa_url is None


def test_download_only_cli_passes_fallback_options(tmp_path, monkeypatch, capsys):
    import download_pdf
    download = Mock(return_value={'provider': 'openalex', 'output_path': '/tmp/paper.pdf'})
    monkeypatch.setattr(download_pdf, 'download_manuscript', download)
    download_pdf.main(['--doi', '10.1002/test', '--output-dir', str(tmp_path)])
    assert download.call_args.args[0] == '10.1002/test'
    assert json.loads(capsys.readouterr().out)['provider'] == 'openalex'


NATURE_DOI = '10.1038/s41467-026-70570-5'
NATURE_PDF = 'https://www.nature.com/articles/s41467-026-70570-5.pdf'
LANDING = f'https://doi.org/{NATURE_DOI}'


def test_landing_page_pdf_is_used_when_openalex_has_no_pdf_link(monkeypatch):
    monkeypatch.setattr(manuscript, 'landing_page_pdf_urls', lambda doi: iter([NATURE_PDF]))
    oa = Mock(return_value='pdf')
    assert manuscript.acquire_manuscript(NATURE_DOI, {}, provider='springer',
        publisher_download=Mock(), openalex_download=oa) == ('openalex', 'pdf')
    oa.assert_called_once_with([NATURE_PDF])


def test_landing_page_is_tried_after_listed_copies_fail(monkeypatch):
    monkeypatch.setattr(manuscript, 'openalex_pdf_urls', lambda doi: [URL])
    monkeypatch.setattr(manuscript, 'landing_page_pdf_urls', lambda doi: iter([URL, NATURE_PDF]))
    oa = Mock(side_effect=[requests.HTTPError('403'), 'pdf'])
    assert manuscript.acquire_manuscript(NATURE_DOI, {}, provider='springer',
        publisher_download=Mock(), openalex_download=oa) == ('openalex', 'pdf')
    assert [call.args[0] for call in oa.call_args_list] == [[URL], [NATURE_PDF]]


def test_landing_page_is_not_needed_when_a_listed_copy_works(monkeypatch):
    monkeypatch.setattr(manuscript, 'openalex_pdf_urls', lambda doi: [URL])
    landing = Mock(side_effect=AssertionError('unnecessary landing page request'))
    monkeypatch.setattr(manuscript, 'landing_page_pdf_urls', landing)
    manuscript.acquire_manuscript(NATURE_DOI, {}, provider='springer',
        publisher_download=Mock(), openalex_download=Mock(return_value='pdf'))
    landing.assert_not_called()


class LandingTransport:
    """Stands in for the supplementary Transport: pages by URL, robots by rule."""

    def __init__(self, pages, disallowed=()):
        self.pages, self.disallowed, self.reads, self.closed = pages, disallowed, [], False

    def read(self, url):
        self.reads.append(url)
        page = self.pages[url]
        if isinstance(page, Exception):
            raise page
        return page.encode(), {'final_url': url}

    def _check_robots(self, url):
        if url in self.disallowed:
            raise manuscript.AcquisitionError('blocked', 'Disallowed by robots policy')

    def close(self):
        self.closed = True


def landing_setup(monkeypatch, work, pages, disallowed=()):
    transport = LandingTransport(pages, disallowed)
    monkeypatch.setattr(manuscript, '_openalex_work', lambda doi: work)
    monkeypatch.setattr(manuscript, 'Transport', lambda policy, root: transport)
    monkeypatch.setattr(manuscript, 'validate_url', lambda url: None)
    return transport


OA_WORK = {'primary_location': {'is_oa': True, 'landing_page_url': LANDING}}
PAGE = (f'<meta name="citation_doi" content="{NATURE_DOI}">'
        f'<meta content="{NATURE_PDF}" name="citation_pdf_url">')


def test_landing_page_declares_pdf(monkeypatch):
    transport = landing_setup(monkeypatch, OA_WORK, {LANDING: PAGE})
    assert list(lookup_landing_pages(NATURE_DOI)) == [NATURE_PDF]
    assert transport.closed


def test_closed_locations_are_never_visited(monkeypatch):
    # Green OA: the publisher's paywalled page must not be mined for a PDF link.
    repository = 'https://repository.example/record'
    work = {'primary_location': {'is_oa': False, 'landing_page_url': LANDING},
            'locations': [{'is_oa': False, 'landing_page_url': LANDING},
                          {'is_oa': True, 'landing_page_url': repository}]}
    transport = landing_setup(monkeypatch, work,
                              {repository: f'<meta name="citation_pdf_url" content="{URL}">'})
    assert list(lookup_landing_pages(NATURE_DOI)) == [URL]
    assert transport.reads == [repository]


def test_closed_work_makes_no_page_requests(monkeypatch):
    transport = landing_setup(monkeypatch, {'primary_location': {'is_oa': False, 'landing_page_url': LANDING}}, {})
    assert list(lookup_landing_pages(NATURE_DOI)) == []
    assert transport.reads == []


def test_robots_disallowed_pdf_is_not_offered(monkeypatch):
    landing_setup(monkeypatch, OA_WORK, {LANDING: PAGE}, disallowed={NATURE_PDF})
    assert list(lookup_landing_pages(NATURE_DOI)) == []


def test_page_for_another_doi_is_ignored(monkeypatch):
    page = PAGE.replace(NATURE_DOI, '10.1038/other', 1)
    landing_setup(monkeypatch, OA_WORK, {LANDING: page})
    assert list(lookup_landing_pages(NATURE_DOI)) == []


def test_relative_pdf_link_resolves_against_the_page(monkeypatch):
    page = '<meta name="citation_pdf_url" content="/paper.pdf">'
    landing_setup(monkeypatch, {'primary_location': {'is_oa': True, 'landing_page_url': 'https://journal.example/a/1'}},
                  {'https://journal.example/a/1': page})
    assert list(lookup_landing_pages(NATURE_DOI)) == ['https://journal.example/paper.pdf']


def test_blocked_page_is_a_permanent_miss(monkeypatch):
    landing_setup(monkeypatch, OA_WORK, {LANDING: manuscript.AcquisitionError('blocked', 'HTTP 403')})
    assert list(lookup_landing_pages(NATURE_DOI)) == []


def test_transient_page_failure_reaches_retry_layer(monkeypatch):
    error = manuscript.AcquisitionError('failed', 'Network transfer failed', retryable=True)
    landing_setup(monkeypatch, OA_WORK, {LANDING: error})
    monkeypatch.setattr(manuscript, 'landing_page_pdf_urls', lookup_landing_pages)
    with pytest.raises(manuscript.AcquisitionError) as caught:
        manuscript.acquire_manuscript(NATURE_DOI, {}, provider='springer',
            publisher_download=Mock(), openalex_download=Mock())
    assert caught.value is error
