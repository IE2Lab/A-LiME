# test_download_and_extract.py
"""
Comprehensive pytest test suite for download_and_extract.py

Tests cover:
1. Provider-specific downloaders (Elsevier, Springer, Wiley, OpenAlex)
2. PDF extraction and metadata preparation
3. Main pipeline orchestration
4. VLM filtering and graph digitization
5. Error handling and edge cases
6. Configuration validation
"""

import json
import os
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch, MagicMock, call, mock_open
from io import BytesIO
import pytest
import requests
from download_and_extract import (
    run_download_and_extraction,
    _download_elsevier,
    _download_springer,
    _download_wiley,
    _download_openalex,
    _prepare_pdf_for_extraction,
)


# ══════════════════════════════════════════════════════════════════
# ───────────────── FIXTURES ─────────────────────────────────────
# ══════════════════════════════════════════════════════════════════

@pytest.fixture
def temp_workspace(tmp_path):
    """Create a temporary workspace with directory structure."""
    workspace = {
        "xml_dir": tmp_path / "xml",
        "image_dir": tmp_path / "images",
        "pdf_dir": tmp_path / "pdf",
        "base": tmp_path,
    }
    for key in ["xml_dir", "image_dir", "pdf_dir"]:
        workspace[key].mkdir(parents=True, exist_ok=True)
    return workspace


@pytest.fixture
def api_keys():
    """Mock API keys for all providers."""
    return {
        'elsevier': 'test_elsevier_key_12345',
        'wiley': 'test_wiley_key_67890',
        'springer': 'test_springer_key_11111',
    }


@pytest.fixture
def sample_elsevier_figures():
    """Sample figure metadata from Elsevier."""
    return [
        {
            'locator': 'fig1',
            'label': 'Figure 1',
            'caption': 'Electrochemical performance of the battery.',
            'mimetype': ['image/png'],
            'quality': 'high',
        },
        {
            'locator': 'fig2',
            'label': 'Figure 2: Cycling data',
            'caption': 'Long-term cycling stability.',
            'mimetype': ['image/jpeg'],
            'quality': 'medium',
        },
    ]


@pytest.fixture
def sample_springer_figures():
    """Sample figure metadata from Springer."""
    return [
        {
            'label': 'Figure 1',
            'caption': 'Energy density comparison.',
            'graphic_url': 'https://example.com/fig1.png',
            'locator': '1',
        },
        {
            'label': 'Figure 2: Cycle life',
            'caption': 'Capacity retention over 1000 cycles.',
            'graphic_url': 'https://example.com/fig2.png',
            'locator': '2',
        },
    ]


@pytest.fixture
def sample_preprocessing_output():
    """Mock Preprocessing class output."""
    return MagicMock(
        metadata={'title': 'High-Performance Lithium-ion Battery Study'},
        texts=['Introduction paragraph...', 'Methods paragraph...', 'Results paragraph...'],
        caption=['Figure 1', 'Figure 2'],
        experimental_texts=['Materials: Li-ion cells...', 'Setup: Three-electrode...'],
    )


@pytest.fixture
def sample_caption_miner_output():
    """Mock CaptionMiner class output."""
    miner = MagicMock()
    miner.index = [(1, 'panel_a'), (2, 'panel_b')]
    miner.cycle_figure_index = miner.index
    return miner


@pytest.fixture
def sample_result_miner_output():
    """Mock ResultMiner class output."""
    miner = MagicMock()
    miner.caption_result_summary = {
        'figure_1': {
            'capacity': '200 mAh/g',
            'efficiency': '95%',
        },
        'figure_2': {
            'cycle_life': '>1000 cycles',
            'retention': '80%',
        },
    }
    miner.graph_text_dict = {
        1: ['Figure 1 shows the cycling performance...'],
        2: ['Figure 2 shows the rate capability...'],
    }
    return miner


# ══════════════════════════════════════════════════════════════════
# ───────────── ELSEVIER DOWNLOAD TESTS ─────────────────────────
# ══════════════════════════════════════════════════════════════════

class TestDownloadElsevier:
    """Test suite for Elsevier XML + image download."""

    @patch('download_and_extract.elsevier_text_download')
    @patch('download_and_extract.get_figure_info')
    @patch('download_and_extract.elsevier_image_download')
    @patch('download_and_extract.Image.open')
    def test_elsevier_successful_download_and_conversion(
        self,
        mock_image_open,
        mock_img_download,
        mock_get_figures,
        mock_text_download,
        temp_workspace,
        api_keys,
        sample_elsevier_figures,
        capsys,
    ):
        """Test successful Elsevier download with image conversion."""
        doi = "10.1016/j.est.2023.108706"
        
        # Setup mocks
        mock_get_figures.return_value = sample_elsevier_figures
        mock_img = MagicMock()
        mock_img.convert.return_value.save = MagicMock()
        mock_image_open.return_value.__enter__.return_value = mock_img
        
        # Execute
        content_path, paper_image_dir = _download_elsevier(
            doi,
            api_keys['elsevier'],
            temp_workspace['xml_dir'],
            temp_workspace['image_dir'],
        )
        
        # Assertions
        assert content_path.endswith('.xml')
        assert paper_image_dir.exists()
        assert (paper_image_dir / 'metadata.json').exists()
        assert (paper_image_dir / 'captions.json').exists()
        
        # Verify metadata
        with open(paper_image_dir / 'metadata.json') as f:
            saved_metadata = json.load(f)
        assert len(saved_metadata) == 2
        assert saved_metadata[0]['label'] == 'Figure 1'
        
        # Verify captions
        with open(paper_image_dir / 'captions.json') as f:
            saved_captions = json.load(f)
        assert len(saved_captions) == 2
        assert saved_captions[0]['caption'] == 'Electrochemical performance of the battery.'
        
        # Verify output messages
        captured = capsys.readouterr()
        assert 'Downloading XML' in captured.out
        assert 'Figure 1' in captured.out
        assert 'captions.json' in captured.out


    @patch('download_and_extract.elsevier_text_download')
    @patch('download_and_extract.get_figure_info')
    @patch('download_and_extract.elsevier_image_download')
    def test_elsevier_handles_failed_image_download(
        self,
        mock_img_download,
        mock_get_figures,
        mock_text_download,
        temp_workspace,
        api_keys,
        sample_elsevier_figures,
        capsys,
    ):
        """Test graceful handling when image download fails."""
        doi = "10.1016/j.est.2023.108706"
        mock_get_figures.return_value = sample_elsevier_figures
        # First image fails, second succeeds
        mock_img_download.side_effect = [
            Exception("API key invalid"),
            None,  # Second call succeeds
        ]
        
        with patch('download_and_extract.Image.open') as mock_image:
            mock_img = MagicMock()
            mock_image.return_value.__enter__.return_value = mock_img
            
            content_path, paper_image_dir = _download_elsevier(
                doi,
                api_keys['elsevier'],
                temp_workspace['xml_dir'],
                temp_workspace['image_dir'],
            )
        
        # Should still create captions for all figures (even those that failed to download)
        with open(paper_image_dir / 'captions.json') as f:
            captions = json.load(f)
        assert len(captions) == 2  # All captions preserved
        
        captured = capsys.readouterr()
        assert 'Warning' in captured.out
        assert 'Could not download image' in captured.out


    @patch('download_and_extract.elsevier_text_download')
    @patch('download_and_extract.get_figure_info')
    def test_elsevier_handles_no_figures(
        self,
        mock_get_figures,
        mock_text_download,
        temp_workspace,
        api_keys,
        capsys,
    ):
        """Test handling of papers with no figures."""
        doi = "10.1016/j.example.2023.000001"
        mock_get_figures.return_value = []
        
        content_path, paper_image_dir = _download_elsevier(
            doi,
            api_keys['elsevier'],
            temp_workspace['xml_dir'],
            temp_workspace['image_dir'],
        )
        
        # Should still create metadata and captions JSON (but empty)
        with open(paper_image_dir / 'metadata.json') as f:
            metadata = json.load(f)
        assert metadata == []
        
        with open(paper_image_dir / 'captions.json') as f:
            captions = json.load(f)
        assert captions == []


    @patch('download_and_extract.elsevier_text_download')
    @patch('download_and_extract.get_figure_info')
    @patch('download_and_extract.elsevier_image_download')
    def test_elsevier_figure_index_extraction_from_label(
        self,
        mock_img_download,
        mock_get_figures,
        mock_text_download,
        temp_workspace,
        api_keys,
    ):
        """Test that figure index is correctly extracted from various label formats."""
        doi = "10.1016/j.example.2023.000001"
        
        figures = [
            {
                'locator': 'fig1',
                'label': 'Figure 5',
                'caption': 'Caption 5',
                'mimetype': ['image/png'],
                'quality': 'high',
            },
            {
                'locator': 'fig2',
                'label': 'Fig. 10: Some Title',
                'caption': 'Caption 10',
                'mimetype': ['image/png'],
                'quality': 'high',
            },
        ]
        mock_get_figures.return_value = figures
        
        with patch('download_and_extract.Image.open') as mock_image:
            mock_img = MagicMock()
            mock_image.return_value.__enter__.return_value = mock_img
            
            _, paper_image_dir = _download_elsevier(
                doi,
                api_keys['elsevier'],
                temp_workspace['xml_dir'],
                temp_workspace['image_dir'],
            )
        
        # Check that expected figure files would be created
        # (Note: we're checking the logic, not actual files since Image.open is mocked)
        with open(paper_image_dir / 'captions.json') as f:
            captions = json.load(f)
        
        assert len(captions) == 2
        assert captions[0]['label'] == 'Figure 5'
        assert captions[1]['label'] == 'Fig. 10: Some Title'


# ══════════════════════════════════════════════════════════════════
# ───────────── SPRINGER DOWNLOAD TESTS ──────────────────────────
# ══════════════════════════════════════════════════════════════════

    @patch('download_and_extract.elsevier_text_download')
    def test_elsevier_metadata_only_response_is_rejected(
        self,
        mock_text_download,
        temp_workspace,
        api_keys,
    ):
        """An abstract-only answer (no entitlement) must not pass as extracted."""
        from download_and_extract import EntitlementError

        doi = "10.1016/j.jpowsour.2026.241452"
        xml_path = temp_workspace['xml_dir'] / "10.1016_j.jpowsour.2026.241452.xml"

        def write_stub(api_key, doi, output):
            Path(output).write_text("<full-text-retrieval-response><coredata>"
                                    "<openaccessArticle>false</openaccessArticle>"
                                    "</coredata><originalText/></full-text-retrieval-response>")
            return Path(output).read_text()
        mock_text_download.side_effect = write_stub

        with pytest.raises(EntitlementError, match="metadata only"):
            _download_elsevier(doi, api_keys['elsevier'],
                               temp_workspace['xml_dir'], temp_workspace['image_dir'])
        assert not xml_path.exists()

    @patch('download_and_extract.elsevier_text_download')
    @patch('download_and_extract.get_figure_info', return_value=[])
    def test_elsevier_fulltext_response_is_accepted(
        self,
        _mock_figures,
        mock_text_download,
        temp_workspace,
        api_keys,
    ):
        mock_text_download.return_value = ("<full-text-retrieval-response><originalText>"
                                           "<ce:sections><ce:para>Body</ce:para></ce:sections>"
                                           "</originalText></full-text-retrieval-response>")
        content_path, _ = _download_elsevier("10.1016/j.est.2023.108706", api_keys['elsevier'],
                                             temp_workspace['xml_dir'], temp_workspace['image_dir'])
        assert content_path.endswith(".xml")


class TestDownloadSpringer:
    """Test suite for Springer Nature JATS XML + image download."""

    @patch('download_and_extract.springer_text_download')
    @patch('download_and_extract.get_springer_figure_info')
    @patch('download_and_extract.springer_image_download')
    def test_springer_successful_download_and_conversion(
        self,
        mock_img_download,
        mock_get_figures,
        mock_text_download,
        temp_workspace,
        api_keys,
        sample_springer_figures,
        capsys,
    ):
        """Test successful Springer Nature download with URL-based images."""
        doi = "10.1007/s10008-020-04517-x"
        
        mock_get_figures.return_value = sample_springer_figures
        mock_img = MagicMock()
        mock_img.convert.return_value.save = MagicMock()
        mock_img_download.return_value = mock_img
        
        content_path, paper_image_dir = _download_springer(
            doi,
            api_keys['springer'],
            temp_workspace['xml_dir'],
            temp_workspace['image_dir'],
        )
        
        assert content_path.endswith('.xml')
        assert (paper_image_dir / 'metadata.json').exists()
        assert (paper_image_dir / 'captions.json').exists()
        
        with open(paper_image_dir / 'captions.json') as f:
            captions = json.load(f)
        assert len(captions) == 2


    @patch('download_and_extract.springer_text_download')
    @patch('download_and_extract.get_springer_figure_info')
    def test_springer_skips_figures_without_graphic_url(
        self,
        mock_get_figures,
        mock_text_download,
        temp_workspace,
        api_keys,
        capsys,
    ):
        """Test that figures without graphic URLs are skipped with warning."""
        doi = "10.1007/s10008-020-04517-x"
        
        figures = [
            {
                'label': 'Figure 1',
                'caption': 'Has URL',
                'graphic_url': 'https://example.com/fig1.png',
                'locator': '1',
            },
            {
                'label': 'Figure 2',
                'caption': 'No URL',
                'graphic_url': '',  # Empty URL
                'locator': '2',
            },
        ]
        mock_get_figures.return_value = figures
        
        _, paper_image_dir = _download_springer(
            doi,
            api_keys['springer'],
            temp_workspace['xml_dir'],
            temp_workspace['image_dir'],
        )
        
        captured = capsys.readouterr()
        assert 'No graphic URL' in captured.out
        
        # All captions should still be saved
        with open(paper_image_dir / 'captions.json') as f:
            captions = json.load(f)
        assert len(captions) == 2


# ══════════════════════════════════════════════════════════════════
# ───────────── WILEY DOWNLOAD TESTS ─────────────────────────────
# ══════════════════════════════════════════════════════════════════

class TestDownloadWiley:
    """Test suite for Wiley PDF download."""

    @patch('download_and_extract.wiley_pdf_download')
    @patch('download_and_extract._prepare_pdf_for_extraction')
    def test_wiley_successful_pdf_download(
        self,
        mock_prepare,
        mock_pdf_download,
        temp_workspace,
        api_keys,
        capsys,
    ):
        """Test successful Wiley PDF download and preparation."""
        doi = "10.1002/batt.202300080"
        
        # Create a fake PDF file
        pdf_file = temp_workspace['pdf_dir'] / "fake.pdf"
        pdf_file.write_bytes(b"%PDF-1.4 fake content")
        mock_pdf_download.return_value = str(pdf_file)
        
        content_path, paper_image_dir = _download_wiley(
            doi,
            api_keys['wiley'],
            temp_workspace['pdf_dir'],
            temp_workspace['image_dir'],
        )
        
        assert content_path == str(pdf_file)
        assert paper_image_dir.exists()
        mock_prepare.assert_called_once_with(str(pdf_file), paper_image_dir)
        
        captured = capsys.readouterr()
        assert 'Downloading PDF' in captured.out


# ══════════════════════════════════════════════════════════════════
# ───────────── OPENALEX DOWNLOAD TESTS ──────────────────────────
# ══════════════════════════════════════════════════════════════════

class TestDownloadOpenAlex:
    """Test suite for Open Access URL download."""

    @patch('download_and_extract.requests.get')
    @patch('download_and_extract._prepare_pdf_for_extraction')
    def test_openalex_successful_pdf_download_from_url(
        self,
        mock_prepare,
        mock_requests_get,
        temp_workspace,
        capsys,
    ):
        """Test successful OA PDF download from direct URL."""
        doi = "10.1234/example.2023.001"
        oa_url = "https://openaccess.example.com/papers/paper.pdf"
        
        # Mock successful response with PDF content
        mock_response = MagicMock()
        mock_response.headers = {'Content-Type': 'application/pdf'}
        mock_response.iter_content.return_value = [
            b'%PDF-1.4\n',
            b'1 0 obj\n',
            b'<< /Type /Catalog >>\n',
            b'endobj\n',
        ]
        mock_requests_get.return_value = mock_response
        
        content_path, paper_image_dir = _download_openalex(
            doi,
            oa_url,
            temp_workspace['pdf_dir'],
            temp_workspace['image_dir'],
        )
        
        assert content_path.endswith('.pdf')
        assert paper_image_dir.exists()
        mock_prepare.assert_called_once()
        
        captured = capsys.readouterr()
        assert 'Downloading Open Access PDF' in captured.out


    def test_openalex_raises_error_on_missing_url(self, temp_workspace):
        """Test that missing OA URL raises ValueError."""
        doi = "10.1234/example.2023.001"
        
        with pytest.raises(ValueError, match="No Open Access PDF URL available"):
            _download_openalex(
                doi,
                None,  # Missing URL
                temp_workspace['pdf_dir'],
                temp_workspace['image_dir'],
            )


    def test_openalex_raises_error_on_empty_url(self, temp_workspace):
        """Test that empty OA URL raises ValueError."""
        doi = "10.1234/example.2023.001"
        
        with pytest.raises(ValueError, match="No Open Access PDF URL available"):
            _download_openalex(
                doi,
                "",  # Empty URL
                temp_workspace['pdf_dir'],
                temp_workspace['image_dir'],
            )


    @patch('download_and_extract.requests.get')
    def test_openalex_raises_error_on_non_pdf_content_type(
        self,
        mock_requests_get,
        temp_workspace,
    ):
        """Test that non-PDF Content-Type raises ValueError."""
        doi = "10.1234/example.2023.001"
        oa_url = "https://example.com/not-pdf"
        
        mock_response = MagicMock()
        mock_response.headers = {'Content-Type': 'text/html'}
        mock_response.iter_content.return_value = [b'<html>Not a PDF</html>']
        mock_requests_get.return_value = mock_response
        
        with pytest.raises(ValueError, match="did not return a PDF"):
            _download_openalex(
                doi,
                oa_url,
                temp_workspace['pdf_dir'],
                temp_workspace['image_dir'],
            )


    @patch('download_and_extract.requests.get')
    def test_openalex_detects_pdf_by_magic_bytes(
        self,
        mock_requests_get,
        temp_workspace,
        capsys,
    ):
        """Test that PDF is detected by magic bytes when Content-Type is missing."""
        doi = "10.1234/example.2023.001"
        oa_url = "https://example.com/paper.pdf"
        
        # Simulate missing Content-Type header but valid PDF magic bytes
        mock_response = MagicMock()
        mock_response.headers = {'Content-Type': ''}  # Empty
        mock_response.iter_content.return_value = [
            b'%PDF-1.4\n',
            b'some pdf content',
        ]
        mock_requests_get.return_value = mock_response
        
        with patch('download_and_extract._prepare_pdf_for_extraction'):
            content_path, paper_image_dir = _download_openalex(
                doi,
                oa_url,
                temp_workspace['pdf_dir'],
                temp_workspace['image_dir'],
            )
        
        assert content_path.endswith('.pdf')
        captured = capsys.readouterr()
        assert 'Saved PDF successfully' in captured.out


    @patch('download_and_extract.requests.get')
    def test_openalex_handles_network_errors(
        self,
        mock_requests_get,
        temp_workspace,
    ):
        """Test handling of network errors during PDF download."""
        doi = "10.1234/example.2023.001"
        oa_url = "https://example.com/paper.pdf"
        
        # Simulate network timeout
        mock_requests_get.side_effect = requests.Timeout("Connection timeout")
        
        with pytest.raises(requests.Timeout):
            _download_openalex(
                doi,
                oa_url,
                temp_workspace['pdf_dir'],
                temp_workspace['image_dir'],
            )


# ══════════════════════════════════════════════════════════════════
# ───────────── PDF EXTRACTION TESTS ────────────────────────────
# ══════════════════════════════════════════════════════════════════

    @patch('download_and_extract.requests.get')
    def test_openalex_falls_back_to_next_oa_location(
        self,
        mock_requests_get,
        temp_workspace,
        capsys,
    ):
        """A blocked publisher URL is skipped in favour of a repository copy."""
        doi = "10.1234/example.2023.001"
        blocked = MagicMock()
        blocked.raise_for_status.side_effect = requests.HTTPError(
            "403 Client Error: Forbidden", response=MagicMock(status_code=403))
        landing = MagicMock()
        landing.headers = {'Content-Type': 'text/html'}
        landing.iter_content.return_value = [b'<html>landing page</html>']
        pdf = MagicMock()
        pdf.headers = {'Content-Type': 'application/pdf'}
        pdf.iter_content.return_value = [b'%PDF-1.4\n', b'content']
        mock_requests_get.side_effect = [blocked, landing, pdf]

        with patch('download_and_extract._prepare_pdf_for_extraction'):
            content_path, _ = _download_openalex(
                doi,
                ["https://publisher.example/pdf", "https://publisher.example/landing",
                 "https://repository.example/paper.pdf"],
                temp_workspace['pdf_dir'],
                temp_workspace['image_dir'],
            )

        assert content_path.endswith('.pdf')
        assert mock_requests_get.call_count == 3
        assert mock_requests_get.call_args_list[2].args[0] == "https://repository.example/paper.pdf"
        out = capsys.readouterr().out
        assert 'trying the next OA location' in out
        assert 'Saved PDF successfully' in out

    @patch('download_and_extract.requests.get')
    def test_openalex_raises_last_error_when_every_location_fails(
        self,
        mock_requests_get,
        temp_workspace,
    ):
        doi = "10.1234/example.2023.001"
        blocked = MagicMock()
        blocked.raise_for_status.side_effect = requests.HTTPError(
            "403 Client Error: Forbidden", response=MagicMock(status_code=403))
        landing = MagicMock()
        landing.headers = {'Content-Type': 'text/html'}
        landing.iter_content.return_value = [b'<html></html>']
        mock_requests_get.side_effect = [blocked, landing]

        with pytest.raises(ValueError, match="did not return a PDF"):
            _download_openalex(
                doi,
                ["https://publisher.example/pdf", "https://publisher.example/landing"],
                temp_workspace['pdf_dir'],
                temp_workspace['image_dir'],
            )
        assert mock_requests_get.call_count == 2


class TestPreparePDFForExtraction:
    """Test suite for PDF figure/caption extraction."""

    @patch('download_and_extract.extract_figures_from_pdf')
    @patch('download_and_extract.extract_captions_from_pdf')
    @patch('download_and_extract.get_wiley_figure_info')
    def test_pdf_extraction_saves_all_metadata(
        self,
        mock_get_info,
        mock_extract_captions,
        mock_extract_figures,
        temp_workspace,
        capsys,
    ):
        """Test that PDF extraction saves metadata and captions."""
        pdf_path = temp_workspace['pdf_dir'] / "test.pdf"
        pdf_path.write_bytes(b"%PDF-1.4 fake")
        
        mock_extract_figures.return_value = ['Figure1.png', 'Figure2.png']
        mock_extract_captions.return_value = [
            {'label': 'Figure 1', 'caption': 'Battery discharge curve'},
            {'label': 'Figure 2', 'caption': 'Cycling performance'},
        ]
        mock_get_info.return_value = [
            {'id': 'fig1', 'title': 'Discharge', 'page': 2},
            {'id': 'fig2', 'title': 'Cycling', 'page': 3},
        ]
        
        _prepare_pdf_for_extraction(pdf_path, temp_workspace['image_dir'])
        
        # Check metadata.json
        assert (temp_workspace['image_dir'] / 'metadata.json').exists()
        with open(temp_workspace['image_dir'] / 'metadata.json') as f:
            metadata = json.load(f)
        assert len(metadata) == 2
        assert metadata[0]['title'] == 'Discharge'
        
        # Check captions.json
        assert (temp_workspace['image_dir'] / 'captions.json').exists()
        with open(temp_workspace['image_dir'] / 'captions.json') as f:
            captions = json.load(f)
        assert len(captions) == 2
        assert captions[0]['caption'] == 'Battery discharge curve'
        
        captured = capsys.readouterr()
        assert 'Extracted 2 figure images' in captured.out
        assert 'Extracted 2 captions' in captured.out


    @patch('download_and_extract.extract_figures_from_pdf')
    @patch('download_and_extract.extract_captions_from_pdf')
    @patch('download_and_extract.get_wiley_figure_info')
    def test_pdf_extraction_handles_empty_results(
        self,
        mock_get_info,
        mock_extract_captions,
        mock_extract_figures,
        temp_workspace,
    ):
        """Test handling of PDFs with no extractable figures or captions."""
        pdf_path = temp_workspace['pdf_dir'] / "empty.pdf"
        pdf_path.write_bytes(b"%PDF-1.4")
        
        mock_extract_figures.return_value = []
        mock_extract_captions.return_value = []
        mock_get_info.return_value = []
        
        _prepare_pdf_for_extraction(pdf_path, temp_workspace['image_dir'])
        
        with open(temp_workspace['image_dir'] / 'captions.json') as f:
            captions = json.load(f)
        assert captions == []


# ══════════════════════════════════════════════════════════════════
# ───────────── MAIN PIPELINE TESTS ──────────────────────────────
# ══════════════════════════════════════════════════════════════════

class TestRunDownloadAndExtraction:
    """Test suite for the main pipeline orchestration."""

    @patch('download_and_extract.detect_provider')
    @patch('download_and_extract._download_elsevier')
    @patch('download_and_extract.Preprocessing')
    @patch('download_and_extract.build_text_llm')
    @patch('download_and_extract.CaptionMiner')
    @patch('download_and_extract.ResultMiner')
    @patch('download_and_extract.is_relevant_plot')
    @patch('download_and_extract.digitize_figure')
    def test_pipeline_complete_flow_with_ocr_digitization(
        self,
        mock_digitize,
        mock_vlm_filter,
        mock_result_miner_cls,
        mock_caption_miner_cls,
        mock_build_llm,
        mock_preprocessing_cls,
        mock_download,
        mock_detect,
        temp_workspace,
        api_keys,
        sample_preprocessing_output,
        sample_caption_miner_output,
        sample_result_miner_output,
        capsys,
    ):
        """Test complete pipeline with OCR digitization method."""
        doi = "10.1016/j.est.2023.108706"
        
        # Setup provider detection
        mock_detect.return_value = 'elsevier'
        
        # Setup download
        xml_file = temp_workspace['xml_dir'] / "test.xml"
        xml_file.write_text("<article><metadata><title>Test</title></metadata></article>")
        mock_download.return_value = (str(xml_file), temp_workspace['image_dir'])
        
        # Create fake figure files
        for i in range(1, 3):
            fig_file = temp_workspace['image_dir'] / f"Figure{i}.png"
            fig_file.write_bytes(b"fake png data")
        
        # Setup preprocessing
        mock_preprocessing_cls.return_value = sample_preprocessing_output
        
        # Setup miners
        mock_caption_miner_cls.return_value = sample_caption_miner_output
        mock_result_miner_cls.return_value = sample_result_miner_output
        mock_build_llm.return_value = MagicMock()
        
        # Setup VLM filter (all images are plots)
        mock_vlm_filter.return_value = True
        
        # Setup digitization
        mock_digitize.return_value = {
            'series': [{'x': [1, 2, 3], 'y': [10, 20, 30]}],
            'warnings': [],
        }
        
        # Execute pipeline
        run_download_and_extraction(
            doi,
            api_keys,
            openai_api_key='test_openai_key',
            digitization_method='ocr',
            use_vlm_filter=False,
        )
        
        # Assertions
        mock_detect.assert_called_once_with(doi)
        mock_download.assert_called_once()
        mock_preprocessing_cls.assert_called_once()
        mock_caption_miner_cls.assert_called_once()
        mock_result_miner_cls.assert_called_once()
        mock_digitize.assert_called()
        
        # Check output file was created
        output_json = temp_workspace['image_dir'] / "extracted_data.json"
        assert output_json.exists()
        
        with open(output_json) as f:
            final_output = json.load(f)
        assert final_output['doi'] == doi
        assert final_output['provider'] == 'elsevier'
        assert final_output['title'] == 'High-Performance Lithium-ion Battery Study'
        assert 'text_extraction' in final_output
        assert 'graph_digitization' in final_output
        # The registry step runs as part of extraction; the suite's fixture
        # disables actual global writes independently of SMILES resolution.
        assert final_output['chemical_registry_update'] == {'status': 'disabled'}


    @patch('download_and_extract.detect_provider')
    @patch('download_and_extract._download_elsevier')
    @patch('download_and_extract.Preprocessing')
    @patch('download_and_extract.build_text_llm')
    @patch('download_and_extract.CaptionMiner')
    @patch('download_and_extract.ResultMiner')
    @patch('download_and_extract.is_relevant_plot')
    @patch('download_and_extract.digitize_figure_vlm')
    def test_pipeline_complete_flow_with_vlm_digitization(
        self,
        mock_digitize_vlm,
        mock_vlm_filter,
        mock_result_miner_cls,
        mock_caption_miner_cls,
        mock_build_llm,
        mock_preprocessing_cls,
        mock_download,
        mock_detect,
        temp_workspace,
        api_keys,
        sample_preprocessing_output,
        sample_caption_miner_output,
        sample_result_miner_output,
    ):
        """Test pipeline with VLM digitization method."""
        doi = "10.1016/j.est.2023.108706"
        mock_detect.return_value = 'elsevier'
        
        xml_file = temp_workspace['xml_dir'] / "test.xml"
        xml_file.write_text("<article></article>")
        mock_download.return_value = (str(xml_file), temp_workspace['image_dir'])
        
        # Create figure and caption files
        fig_file = temp_workspace['image_dir'] / "Figure1.png"
        fig_file.write_bytes(b"fake png")
        
        captions_file = temp_workspace['image_dir'] / "captions.json"
        captions_file.write_text(json.dumps([
            {'label': 'Figure 1', 'caption': 'Battery performance'}
        ]))
        
        mock_preprocessing_cls.return_value = sample_preprocessing_output
        mock_caption_miner_cls.return_value = sample_caption_miner_output
        mock_result_miner_cls.return_value = sample_result_miner_output
        mock_build_llm.return_value = MagicMock()
        mock_vlm_filter.return_value = True
        
        mock_digitize_vlm.return_value = {
            'series': [{'x': [1, 2], 'y': [10, 20]}],
            'warnings': [],
        }
        
        # Execute with VLM digitization
        run_download_and_extraction(
            doi,
            api_keys,
            openai_api_key='test_key',
            digitization_method='vlm',
            vlm_model='openai/gpt-4o',
            use_vlm_filter=True,
        )
        
        # Verify VLM digitizer was called with caption context
        mock_digitize_vlm.assert_called()
        call_args = mock_digitize_vlm.call_args
        assert 'caption_text' in call_args.kwargs
        assert call_args.kwargs['vlm_model'] == 'openai/gpt-4o'


    @patch('download_and_extract.detect_provider')
    def test_pipeline_tries_openalex_if_api_key_missing(
        self,
        mock_detect,
        api_keys,
        capsys,
    ):
        """A missing key only fails after the OpenAlex lookup finds no PDF."""
        doi = "10.1016/j.est.2023.108706"
        mock_detect.return_value = 'elsevier'
        
        # Don't provide elsevier key
        incomplete_keys = {'wiley': 'key', 'springer': 'key'}
        
        from libs.crawling.manuscript import NoOpenAccessPDF
        with patch('libs.crawling.manuscript.openalex_pdf_urls', return_value=[]) as lookup:
            with pytest.raises(NoOpenAccessPDF):
                run_download_and_extraction(doi, incomplete_keys)
        lookup.assert_called_once_with(doi)

        captured = capsys.readouterr()
        assert 'No API key configured' in captured.out


    @patch('download_and_extract.detect_provider')
    def test_pipeline_allows_openalex_without_api_key(
        self,
        mock_detect,
        temp_workspace,
    ):
        """Test that OpenAlex provider doesn't require API key."""
        doi = "10.1234/example"
        oa_url = "https://example.com/paper.pdf"
        mock_detect.return_value = 'openalex'
        
        api_keys_without_openalex = {
            'elsevier': 'key1',
            'wiley': 'key2',
            'springer': 'key3',
            # No openalex key needed
        }
        
        with patch('download_and_extract._download_openalex') as mock_download:
            mock_download.side_effect = Exception("Simulated download error")
            
            try:
                run_download_and_extraction(
                    doi,
                    api_keys_without_openalex,
                    oa_url=oa_url,
                )
            except Exception:
                pass  # Expected to raise for openalex


    @patch('download_and_extract.detect_provider')
    @patch('download_and_extract._download_elsevier')
    @patch('download_and_extract.Preprocessing')
    @patch('download_and_extract.build_text_llm')
    @patch('download_and_extract.CaptionMiner')
    def test_pipeline_terminates_if_no_target_figures_found(
        self,
        mock_caption_miner_cls,
        mock_build_llm,
        mock_preprocessing_cls,
        mock_download,
        mock_detect,
        temp_workspace,
        api_keys,
        sample_preprocessing_output,
        capsys,
    ):
        """Test that pipeline terminates gracefully if CaptionMiner finds no target figures."""
        doi = "10.1016/j.est.2023.108706"
        mock_detect.return_value = 'elsevier'
        
        xml_file = temp_workspace['xml_dir'] / "test.xml"
        xml_file.write_text("<article></article>")
        mock_download.return_value = (str(xml_file), temp_workspace['image_dir'])
        
        mock_preprocessing_cls.return_value = sample_preprocessing_output
        mock_build_llm.return_value = MagicMock()
        
        # CaptionMiner finds no figures
        mock_cm = MagicMock()
        mock_cm.cycle_figure_index = None
        mock_cm.index = []
        mock_caption_miner_cls.return_value = mock_cm
        
        run_download_and_extraction(
            doi,
            api_keys,
            openai_api_key='test_key',
        )
        
        captured = capsys.readouterr()
        assert 'No target figures/graphs were found' in captured.out


    @patch('download_and_extract.detect_provider')
    @patch('download_and_extract._download_springer')
    def test_pipeline_reraises_openalex_exceptions(
        self,
        mock_download,
        mock_detect,
        api_keys,
    ):
        """Test that exceptions for OpenAlex provider are re-raised."""
        doi = "10.1234/example"
        oa_url = "https://example.com/paper.pdf"
        mock_detect.return_value = 'openalex'
        
        mock_download.side_effect = Exception("Network error")
        
        with patch('download_and_extract._download_openalex') as mock_oa:
            mock_oa.side_effect = Exception("Download failed")
            
            with pytest.raises(Exception, match="Download failed"):
                run_download_and_extraction(
                    doi,
                    api_keys,
                    oa_url=oa_url,
                )


    @patch('download_and_extract.detect_provider')
    @patch('download_and_extract._download_elsevier')
    @patch('download_and_extract.Preprocessing')
    @patch('download_and_extract.build_text_llm')
    @patch('download_and_extract.CaptionMiner')
    @patch('download_and_extract.ResultMiner')
    @patch('download_and_extract.All_ExperimentalMiner')
    @patch('download_and_extract.Merge')
    def test_pipeline_with_experimental_miner(
        self,
        mock_merge_cls,
        mock_em_cls,
        mock_result_miner_cls,
        mock_caption_miner_cls,
        mock_build_llm,
        mock_preprocessing_cls,
        mock_download,
        mock_detect,
        temp_workspace,
        api_keys,
        sample_preprocessing_output,
        sample_caption_miner_output,
        sample_result_miner_output,
    ):
        """Test pipeline with experimental section mining."""
        doi = "10.1016/j.est.2023.108706"
        mock_detect.return_value = 'elsevier'
        
        xml_file = temp_workspace['xml_dir'] / "test.xml"
        xml_file.write_text("<article></article>")
        mock_download.return_value = (str(xml_file), temp_workspace['image_dir'])
        
        # Create figure file
        fig_file = temp_workspace['image_dir'] / "Figure1.png"
        fig_file.write_bytes(b"fake")
        
        prep = sample_preprocessing_output
        prep.experimental_texts = ['Materials: ...", "Method: ...']  # Has experimental section
        mock_preprocessing_cls.return_value = prep
        
        mock_caption_miner_cls.return_value = sample_caption_miner_output
        mock_result_miner_cls.return_value = sample_result_miner_output
        mock_build_llm.return_value = MagicMock()
        
        # Setup ExperimentalMiner
        mock_em = MagicMock()
        mock_em.material = ['Li2O', 'NaCl']
        mock_em.measurement = ['XRD', 'BET']
        mock_em.cell_summary = {'material': 'test'}
        mock_em.summary_dict = {'summary': 'test'}
        mock_em_cls.return_value = mock_em
        
        # Setup Merge
        mock_merge = MagicMock()
        mock_merge.merge_summary = {'merged': 'data'}
        mock_merge_cls.return_value = mock_merge
        
        with patch('download_and_extract.is_relevant_plot', return_value=True):
            with patch('download_and_extract.digitize_figure', return_value=None):
                run_download_and_extraction(
                    doi,
                    api_keys,
                    openai_api_key='test_key',
                )
        
        # Verify experimental pipeline was invoked
        mock_em_cls.assert_called_once()
        mock_merge_cls.assert_called_once()

    @patch('download_and_extract.detect_provider')
    @patch('download_and_extract._download_elsevier')
    @patch('download_and_extract.Preprocessing')
    @patch('download_and_extract.build_text_llm')
    @patch('download_and_extract.CaptionMiner')
    @patch('download_and_extract.ResultMiner')
    @patch('download_and_extract.All_ExperimentalMiner')
    @patch('download_and_extract.report_issue')
    def test_experimental_miner_failure_keeps_digitized_figures(
        self,
        mock_report,
        mock_em_cls,
        mock_result_miner_cls,
        mock_caption_miner_cls,
        mock_build_llm,
        mock_preprocessing_cls,
        mock_download,
        mock_detect,
        temp_workspace,
        api_keys,
        sample_preprocessing_output,
        sample_caption_miner_output,
        sample_result_miner_output,
    ):
        """Step 6 blowing up must not throw away steps 1-5 (or fail the paper)."""
        doi = "10.1016/j.est.2023.108706"
        mock_detect.return_value = 'elsevier'

        xml_file = temp_workspace['xml_dir'] / "test.xml"
        xml_file.write_text("<article></article>")
        mock_download.return_value = (str(xml_file), temp_workspace['image_dir'])
        (temp_workspace['image_dir'] / "Figure1.png").write_bytes(b"fake")

        prep = sample_preprocessing_output
        prep.experimental_texts = ['Materials: ...', 'Method: ...']
        mock_preprocessing_cls.return_value = prep
        mock_caption_miner_cls.return_value = sample_caption_miner_output
        mock_result_miner_cls.return_value = sample_result_miner_output
        mock_build_llm.return_value = MagicMock()
        # The error from the failing runs: the model answered PROMPT_CELL
        # with something that was not a list of cells.
        mock_em_cls.side_effect = TypeError("string indices must be integers")

        digitized = {"series": [{"label": "A", "data_points": [{"x": 1, "y": 2}]}],
                     "warnings": []}
        with patch('download_and_extract.is_relevant_plot', return_value=True), \
             patch('download_and_extract.digitize_figure', return_value=digitized):
            result = run_download_and_extraction(doi, api_keys, openai_api_key='test_key')

        assert result["status"] == "extracted"
        saved = json.loads(Path(result["output_path"]).read_text())
        assert saved["graph_digitization"]  # figures survived
        assert saved["text_extraction"] == sample_result_miner_output.caption_result_summary
        kinds = [c.args[0] for c in mock_report.call_args_list]
        assert "experimental_merge_failed" in kinds
        assert "extraction_failed" not in kinds


# ══════════════════════════════════════════════════════════════════
# ───────────── VLM FILTERING TESTS ─────────────────────────────
# ══════════════════════════════════════════════════════════════════

class TestVLMFiltering:
    """Test suite for VLM-based figure filtering."""

    @patch('download_and_extract.detect_provider')
    @patch('download_and_extract._download_elsevier')
    @patch('download_and_extract.Preprocessing')
    @patch('download_and_extract.build_text_llm')
    @patch('download_and_extract.CaptionMiner')
    @patch('download_and_extract.ResultMiner')
    @patch('download_and_extract.is_relevant_plot')
    @patch('download_and_extract.digitize_figure')
    def test_vlm_filter_skips_non_plot_images(
        self,
        mock_digitize,
        mock_vlm_filter,
        mock_result_miner_cls,
        mock_caption_miner_cls,
        mock_build_llm,
        mock_preprocessing_cls,
        mock_download,
        mock_detect,
        temp_workspace,
        api_keys,
        sample_preprocessing_output,
        sample_caption_miner_output,
        sample_result_miner_output,
        capsys,
    ):
        """Test that VLM filter correctly skips non-plot images."""
        doi = "10.1016/j.est.2023.108706"
        mock_detect.return_value = 'elsevier'
        
        xml_file = temp_workspace['xml_dir'] / "test.xml"
        xml_file.write_text("<article></article>")
        mock_download.return_value = (str(xml_file), temp_workspace['image_dir'])
        
        # Create 3 figure files
        for i in range(1, 4):
            fig_file = temp_workspace['image_dir'] / f"Figure{i}.png"
            fig_file.write_bytes(b"fake")
        
        mock_preprocessing_cls.return_value = sample_preprocessing_output
        mock_caption_miner_cls.return_value = sample_caption_miner_output
        mock_result_miner_cls.return_value = sample_result_miner_output
        mock_build_llm.return_value = MagicMock()
        
        # First is plot, second is icon, third is photo
        sample_caption_miner_output.index.append((3, 'panel_c'))
        mock_vlm_filter.side_effect = [True, False, False]
        
        mock_digitize.return_value = {'series': []}
        run_download_and_extraction(
            doi,
            api_keys,
            openai_api_key='test_key',
            use_vlm_filter=True,
        )
        mock_digitize.assert_called_once()
        assert mock_digitize.call_args.kwargs['image_path'].name == 'Figure1.png'
        
        captured = capsys.readouterr()
        # Should skip 2 images
        assert captured.out.count('classified as non-plot') == 2


    @patch('download_and_extract.detect_provider')
    @patch('download_and_extract._download_elsevier')
    @patch('download_and_extract.Preprocessing')
    @patch('download_and_extract.build_text_llm')
    @patch('download_and_extract.CaptionMiner')
    @patch('download_and_extract.ResultMiner')
    @patch('download_and_extract.digitize_figure')
    def test_vlm_filter_disabled_digitizes_all_figures(
        self,
        mock_digitize,
        mock_result_miner_cls,
        mock_caption_miner_cls,
        mock_build_llm,
        mock_preprocessing_cls,
        mock_download,
        mock_detect,
        temp_workspace,
        api_keys,
        sample_preprocessing_output,
        sample_caption_miner_output,
        sample_result_miner_output,
    ):
        """Test that disabling VLM filter attempts to digitize all figures."""
        doi = "10.1016/j.est.2023.108706"
        mock_detect.return_value = 'elsevier'
        
        xml_file = temp_workspace['xml_dir'] / "test.xml"
        xml_file.write_text("<article></article>")
        mock_download.return_value = (str(xml_file), temp_workspace['image_dir'])
        
        # Create 2 figure files
        for i in range(1, 3):
            fig_file = temp_workspace['image_dir'] / f"Figure{i}.png"
            fig_file.write_bytes(b"fake")
        
        mock_preprocessing_cls.return_value = sample_preprocessing_output
        mock_caption_miner_cls.return_value = sample_caption_miner_output
        mock_result_miner_cls.return_value = sample_result_miner_output
        mock_build_llm.return_value = MagicMock()
        mock_digitize.return_value = {'series': []}
        
        with patch('download_and_extract.is_relevant_plot') as mock_filter:
            # is_relevant_plot should NOT be called when use_vlm_filter=False
            run_download_and_extraction(
                doi,
                api_keys,
                openai_api_key='test_key',
                use_vlm_filter=False,  # Disabled
            )
        
        # VLM filter should not be called
        mock_filter.assert_not_called()
        # But digitization should still be attempted
        assert mock_digitize.call_count == 2


# ══════════════════════════════════════════════════════════════════
# ───────────── PROVIDER DETECTION TESTS ────────────────────────
# ══════════════════════════════════════════════════════════════════

class TestProviderDetection:
    """Test suite for provider auto-detection."""

    @patch('download_and_extract.detect_provider')
    @patch('download_and_extract._download_elsevier')
    def test_forced_provider_overrides_detection(
        self,
        mock_download,
        mock_detect,
        temp_workspace,
        api_keys,
    ):
        """Test that provider parameter overrides auto-detection."""
        doi = "10.1016/j.est.2023.108706"
        
        # Make detection return springer (wrong)
        mock_detect.return_value = 'springer'
        
        xml_file = temp_workspace['xml_dir'] / "test.xml"
        xml_file.write_text("<article></article>")
        mock_download.return_value = (str(xml_file), temp_workspace['image_dir'])
        
        with patch('download_and_extract.Preprocessing'):
            with patch('download_and_extract.build_text_llm'):
                with patch('download_and_extract.CaptionMiner') as mock_cm:
                    mock_cm.return_value.cycle_figure_index = None
                    
                    # Force elsevier provider
                    run_download_and_extraction(
                        doi,
                        api_keys,
                        openai_api_key='test_key',
                        provider='elsevier',  # Override
                    )
        
        # detect_provider should not be called
        mock_detect.assert_not_called()
        # But elsevier download should be called
        mock_download.assert_called_once()


# ══════════════════════════════════════════════════════════════════
# ───────────── EDGE CASES & ERROR HANDLING ─────────────────────
# ══════════════════════════════════════════════════════════════════

class TestEdgeCasesAndErrorHandling:
    """Test suite for error handling and edge cases."""

    @patch('download_and_extract.detect_provider')
    def test_unsupported_provider_error(
        self,
        mock_detect,
        api_keys,
        capsys,
    ):
        """Test handling of unsupported provider."""
        doi = "10.1234/example"
        mock_detect.return_value = 'unknown_provider'
        
        run_download_and_extraction(
            doi,
            api_keys,
        )
        
        captured = capsys.readouterr()
        assert 'Unsupported provider' in captured.out


    @patch('download_and_extract.detect_provider')
    @patch('download_and_extract._download_elsevier')
    def test_failed_publisher_and_no_oa_copy_reaches_caller(
        self,
        mock_download,
        mock_detect,
        api_keys,
        capsys,
    ):
        """Exhausted fallback propagates the publisher error for flow retries."""
        doi = "10.1016/j.est.2023.108706"
        mock_detect.return_value = 'elsevier'
        mock_download.side_effect = Exception("API Error: 403 Forbidden")
        
        with patch('libs.crawling.manuscript.openalex_pdf_urls', return_value=[]) as lookup:
            with pytest.raises(Exception, match="API Error: 403 Forbidden"):
                run_download_and_extraction(doi, api_keys)
        lookup.assert_called_once_with(doi)

        captured = capsys.readouterr()
        assert 'Error during download' in captured.out


    def test_doi_sanitization(self, temp_workspace, api_keys):
        """Test that DOI special characters are properly escaped."""
        doi_with_slashes = "10.1016/j.est.2023.108706"
        
        with patch('download_and_extract.elsevier_text_download'):
            with patch('download_and_extract.get_figure_info', return_value=[]):
                _, paper_image_dir = _download_elsevier(
                    doi_with_slashes,
                    api_keys['elsevier'],
                    temp_workspace['xml_dir'],
                    temp_workspace['image_dir'],
                )
        
        # Check that directory name is sanitized
        assert "/" not in paper_image_dir.name
        assert "_" in paper_image_dir.name  # Slashes replaced with underscores


# ══════════════════════════════════════════════════════════════════
# ───────────── PARAMETRIZED TESTS ───────────────────────────────
# ══════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("doi,expected_provider", [
    ("10.1016/j.est.2023.108706", "elsevier"),
    ("10.1007/s10008-020-04517-x", "springer"),
    ("10.1002/batt.202300080", "wiley"),
])
def test_doi_provider_association(doi, expected_provider):
    """Test that DOI prefixes are associated with correct providers."""
    # This test documents the expected mapping
    # (Actual detection happens in detect_provider function)
    assert doi.startswith("10.")  # All DOIs start with 10.
    
    if expected_provider == "elsevier":
        assert "1016" in doi  # Elsevier prefix
    elif expected_provider == "springer":
        assert "1007" in doi  # Springer prefix
    elif expected_provider == "wiley":
        assert "1002" in doi  # Wiley prefix


# ══════════════════════════════════════════════════════════════════
# ───────────── INTEGRATION TESTS ────────────────────────────────
# ══════════════════════════════════════════════════════════════════

class TestIntegration:
    """Integration tests combining multiple components."""

    @patch('download_and_extract.detect_provider')
    @patch('download_and_extract._download_springer')
    @patch('download_and_extract.Preprocessing')
    @patch('download_and_extract.build_text_llm')
    @patch('download_and_extract.CaptionMiner')
    @patch('download_and_extract.ResultMiner')
    def test_full_pipeline_springer_workflow(
        self,
        mock_result_miner_cls,
        mock_caption_miner_cls,
        mock_build_llm,
        mock_preprocessing_cls,
        mock_download,
        mock_detect,
        temp_workspace,
        api_keys,
        sample_preprocessing_output,
        sample_caption_miner_output,
        sample_result_miner_output,
    ):
        """Test complete workflow with Springer provider."""
        doi = "10.1007/s10008-020-04517-x"
        mock_detect.return_value = 'springer'
        
        xml_file = temp_workspace['xml_dir'] / "springer_paper.xml"
        xml_file.write_text('<article xmlns="http://jats.nlm.nih.gov"><jats:title>Test</jats:title></article>')
        mock_download.return_value = (str(xml_file), temp_workspace['image_dir'])
        
        fig_file = temp_workspace['image_dir'] / "Figure1.png"
        fig_file.write_bytes(b"fake image")
        
        mock_preprocessing_cls.return_value = sample_preprocessing_output
        mock_caption_miner_cls.return_value = sample_caption_miner_output
        mock_result_miner_cls.return_value = sample_result_miner_output
        mock_build_llm.return_value = MagicMock()
        
        with patch('download_and_extract.digitize_figure', return_value={'series': []}):
            run_download_and_extraction(
                doi,
                api_keys,
                openai_api_key='test_key',
            )
        
        # Verify output exists
        assert (temp_workspace['image_dir'] / "extracted_data.json").exists()


# ══════════════════════════════════════════════════════════════════
# ───────────── LOCAL PDF PATH (--pdf) ─────────────────────────────
# ══════════════════════════════════════════════════════════════════

class TestLocalPdfExtraction:
    """The --pdf path skips the download and reuses the rest of the pipeline."""

    @staticmethod
    def _fake_prepare(pdf_path, paper_image_dir):
        """Stand-in for figure/caption extraction: drop one figure + captions."""
        (paper_image_dir / "Figure1.png").write_bytes(b"fake png")
        (paper_image_dir / "captions.json").write_text(json.dumps(
            [{"label": "Figure 1", "caption": "Cycling performance"}]))

    @patch('download_and_extract._prepare_pdf_for_extraction')
    @patch('download_and_extract.Preprocessing')
    @patch('download_and_extract.build_text_llm')
    @patch('download_and_extract.CaptionMiner')
    @patch('download_and_extract.ResultMiner')
    @patch('download_and_extract.digitize_figure')
    def test_happy_path_writes_output_under_local_image_dir(
        self, mock_digitize, mock_result_miner_cls, mock_caption_miner_cls,
        mock_build_llm, mock_preprocessing_cls, mock_prepare, tmp_path,
        sample_preprocessing_output, sample_caption_miner_output, sample_result_miner_output,
    ):
        import download_and_extract as D
        pdf = tmp_path / "my paper.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        mock_prepare.side_effect = self._fake_prepare
        mock_preprocessing_cls.return_value = sample_preprocessing_output
        mock_caption_miner_cls.return_value = sample_caption_miner_output
        mock_result_miner_cls.return_value = sample_result_miner_output
        mock_build_llm.return_value = MagicMock()
        mock_digitize.return_value = {'series': [{'x': [1], 'y': [2]}], 'warnings': []}

        with patch.object(D, "LOCAL_IMAGE_DIR", tmp_path / "local_LMB_image"):
            results = D.run_local_pdf_extraction([str(pdf)], openai_api_key="k",
                                                 use_vlm_filter=False, digitization_method="ocr")

        assert len(results) == 1
        r = results[0]
        assert r["status"] == "extracted" and r["provider"] == "local" and r["doi"] == "my paper"
        out = tmp_path / "local_LMB_image" / "my paper" / "extracted_data.json"
        assert Path(r["output_path"]) == out and out.exists()
        saved = json.loads(out.read_text())
        assert saved["provider"] == "local" and saved["doi"] == "my paper"
        assert "graph_digitization" in saved and "text_extraction" in saved
        # figure/caption extraction ran on the given PDF into the per-paper dir
        called_pdf, called_dir = mock_prepare.call_args.args
        assert Path(called_pdf) == pdf and called_dir == out.parent
        # Preprocessing read text straight from the PDF with the local provider
        kwargs = mock_preprocessing_cls.call_args.kwargs
        assert mock_preprocessing_cls.call_args.args[0] == str(pdf)
        assert kwargs["provider"] == "local" and kwargs["paper_image_dir"] == out.parent

    def test_doi_labels_a_single_pdf(self, tmp_path):
        import download_and_extract as D
        pdf = tmp_path / "x.pdf"; pdf.write_bytes(b"%PDF")
        captured = {}

        def fake_pipeline(doi, provider, content_path, paper_image_dir, **kw):
            captured.update(doi=doi, provider=provider, dir=paper_image_dir)
            return {"status": "extracted"}

        with patch.object(D, "LOCAL_IMAGE_DIR", tmp_path / "out"), \
             patch.object(D, "_prepare_pdf_for_extraction"), \
             patch.object(D, "_run_extraction_pipeline", side_effect=fake_pipeline):
            D.run_local_pdf_extraction([pdf], doi="10.1000/abc.123")
        assert captured["doi"] == "10.1000/abc.123" and captured["provider"] == "local"
        assert captured["dir"] == tmp_path / "out" / "10.1000_abc.123"

    def test_doi_with_several_pdfs_is_rejected(self, tmp_path):
        import download_and_extract as D
        with pytest.raises(ValueError):
            D.run_local_pdf_extraction([tmp_path / "a.pdf", tmp_path / "b.pdf"], doi="10.1/x")

    def test_missing_pdf_reports_status_without_raising(self, tmp_path):
        import download_and_extract as D
        with patch.object(D, "LOCAL_IMAGE_DIR", tmp_path / "out"):
            [r] = D.run_local_pdf_extraction([tmp_path / "nope.pdf"])
        assert r["status"] == "pdf_not_found" and r["provider"] == "local"

    def test_figure_extraction_failure_reports_status(self, tmp_path):
        import download_and_extract as D
        pdf = tmp_path / "bad.pdf"; pdf.write_bytes(b"%PDF")
        with patch.object(D, "LOCAL_IMAGE_DIR", tmp_path / "out"), \
             patch.object(D, "_prepare_pdf_for_extraction", side_effect=RuntimeError("no images")):
            [r] = D.run_local_pdf_extraction([pdf])
        assert r["status"] == "prepare_failed"

    def test_several_pdfs_run_in_order(self, tmp_path):
        import download_and_extract as D
        pdfs = []
        for name in ("one", "two"):
            p = tmp_path / f"{name}.pdf"; p.write_bytes(b"%PDF"); pdfs.append(p)
        seen = []
        with patch.object(D, "LOCAL_IMAGE_DIR", tmp_path / "out"), \
             patch.object(D, "_prepare_pdf_for_extraction"), \
             patch.object(D, "_run_extraction_pipeline",
                          side_effect=lambda doi, *a, **k: seen.append(doi) or {"status": "extracted", "doi": doi}):
            results = D.run_local_pdf_extraction(pdfs)
        assert seen == ["one", "two"] and [r["doi"] for r in results] == ["one", "two"]


class TestCliPdfArguments:
    def _parse(self, monkeypatch, argv):
        import sys
        import download_and_extract as D
        monkeypatch.setattr(sys, "argv", ["download_and_extract.py", *argv])
        return D.parse_args()

    def test_pdf_paths_without_doi(self, monkeypatch, tmp_path):
        a = tmp_path / "a.pdf"; b = tmp_path / "b.pdf"
        a.write_bytes(b"%PDF"); b.write_bytes(b"%PDF")
        args = self._parse(monkeypatch, ["--pdf", str(a), str(b)])
        assert args.pdf == [str(a), str(b)] and args.doi is None

    def test_doi_with_one_pdf_is_allowed(self, monkeypatch, tmp_path):
        a = tmp_path / "a.pdf"; a.write_bytes(b"%PDF")
        args = self._parse(monkeypatch, ["--pdf", str(a), "--doi", "10.1/x"])
        assert args.doi == "10.1/x" and args.pdf == [str(a)]

    @pytest.mark.parametrize("extra", [
        ["--doi", "10.1/x", "--pdf", "A", "B"],   # doi + several pdfs
        ["--pdf", "A", "--provider", "wiley"],    # provider with pdf
        ["--pdf", "MISSING.pdf"],                 # nonexistent file
        [],                                        # neither doi nor pdf
    ])
    def test_invalid_combinations_exit(self, monkeypatch, tmp_path, extra):
        for i, tok in enumerate(extra):
            if tok in ("A", "B"):
                p = tmp_path / f"{tok}.pdf"; p.write_bytes(b"%PDF"); extra[i] = str(p)
        with pytest.raises(SystemExit):
            self._parse(monkeypatch, extra)

    def test_plain_doi_still_works(self, monkeypatch):
        args = self._parse(monkeypatch, ["10.1016/j.est.2023.108706"])
        assert args.doi == "10.1016/j.est.2023.108706" and args.pdf is None


# ══════════════════════════════════════════════════════════════════
# ───────────── REUSED FIGURES (--figures-from) ──────────────────
# ══════════════════════════════════════════════════════════════════

def _prediction(panel="a"):
    return {"schema_version": 8, "method": "vlm", "model": "ollama/qwen3.8:27b",
            "panels": {panel: {"property_fom": ["coulombic_efficiency"]}},
            "series": [{"label": "DME", "panel": panel, "data_points": [{"x": 1, "y": 99}],
                        "electrolyte": {"solvents": [{"name": "DME"}], "salts": [{"name": "LiFSI"}]}}]}


@pytest.fixture
def benchmark_paper(tmp_path):
    """A Source Data benchmark paper: predictions under pred/<run>/, images beside pred/."""
    paper = tmp_path / "bench" / "10.1038_x"
    run = paper / "pred" / "run"
    run.mkdir(parents=True)
    for n, panel in ((10, "b"), (5, "a")):
        (run / f"Fig{n}_vlm.json").write_text(json.dumps(_prediction(panel)))
        (paper / f"Fig{n}.png").write_bytes(b"png")
    (run / "Fig5_vlm.raw.json").write_text("{}")      # not a prediction file
    return run


class TestLoadExistingFigures:
    def test_benchmark_predictions_become_graph_digitization(self, benchmark_paper, tmp_path):
        import download_and_extract as D
        out = tmp_path / "paper"; out.mkdir()
        (out / "Figure10.png").write_bytes(b"from the pdf")
        figures = D.load_existing_figures(benchmark_paper, out)
        assert list(figures) == ["Figure5", "Figure10"]
        assert figures["Figure5"]["target_panels"] == ["a"] and figures["Figure5"]["source"] == "Figure5.png"
        assert figures["Figure5"]["series"][0]["label"] == "DME" and figures["Figure5"]["model"] == "ollama/qwen3.8:27b"
        assert (out / "Figure5.png").read_bytes() == b"png"
        assert (out / "Figure10.png").read_bytes() == b"from the pdf"     # the paper's own image is kept

    def test_an_extracted_data_json_is_reused_as_is(self, tmp_path):
        import download_and_extract as D
        doc = tmp_path / "old" / "extracted_data.json"
        doc.parent.mkdir()
        doc.write_text(json.dumps({"graph_digitization": {"Figure2": _prediction(), "junk": None}}))
        assert list(D.load_existing_figures(doc)) == ["Figure2"]
        assert list(D.load_existing_figures(doc.parent)) == ["Figure2"]

    def test_an_empty_directory_gives_nothing(self, tmp_path):
        import download_and_extract as D
        assert D.load_existing_figures(tmp_path) == {}


class TestFiguresFromPipeline:
    @patch('download_and_extract.detect_provider', return_value='elsevier')
    @patch('download_and_extract._download_elsevier')
    @patch('download_and_extract.Preprocessing')
    @patch('download_and_extract.build_text_llm')
    @patch('download_and_extract.CaptionMiner')
    @patch('download_and_extract.ResultMiner')
    @patch('download_and_extract.digitize_figure')
    @patch('download_and_extract.digitize_figure_vlm')
    def test_reused_figures_skip_mining_and_digitization(
            self, mock_vlm, mock_ocr, mock_rm, mock_cm, mock_llm, mock_pp, mock_download, mock_detect,
            temp_workspace, api_keys, sample_preprocessing_output, benchmark_paper):
        xml_file = temp_workspace['xml_dir'] / "test.xml"
        xml_file.write_text("<article/>")
        mock_download.return_value = (str(xml_file), temp_workspace['image_dir'])
        mock_pp.return_value = sample_preprocessing_output
        mock_llm.return_value = MagicMock()

        outcome = run_download_and_extraction(
            "10.1016/j.x.2026.1", api_keys, openai_api_key="k", digitization_method="vlm",
            use_vlm_filter=False, sources=("tables",), figures_from=str(benchmark_paper))

        mock_cm.assert_not_called(); mock_rm.assert_not_called()
        mock_vlm.assert_not_called(); mock_ocr.assert_not_called()
        output = json.loads((temp_workspace['image_dir'] / "extracted_data.json").read_text())
        assert list(output["graph_digitization"]) == ["Figure5", "Figure10"]
        assert output["figures_from"] == str(benchmark_paper)
        assert output["sources"] == ["tables", "figures"]
        assert outcome["status"] == "extracted"

    def test_si_extraction_never_gets_the_reused_figures(self, monkeypatch):
        import download_and_extract as D
        seen = {}
        monkeypatch.setattr(D, "_extract_one", lambda doi, keys, **kw: seen.setdefault("main", kw) and
                            {"status": "extracted", "output_path": None})
        def fake_si(paper, keys, mode, options, extraction_options, **kw):
            seen["si"] = extraction_options
            return None, []
        monkeypatch.setattr(D, "run_supplementary_extraction", fake_si)
        D._run_download_and_extraction("10.1/x", {}, sources=("tables",), figures_from="pred/run")
        assert seen["main"]["figures_from"] == "pred/run"
        assert "figures_from" not in seen["si"]


class TestCliFiguresFrom:
    def _parse(self, monkeypatch, argv):
        import sys
        import download_and_extract as D
        monkeypatch.setattr(sys, "argv", ["download_and_extract.py", *argv])
        return D.parse_args()

    def test_existing_path_is_accepted(self, monkeypatch, benchmark_paper):
        args = self._parse(monkeypatch, ["10.1038/x", "--figures-from", str(benchmark_paper)])
        assert args.figures_from == str(benchmark_paper)

    def test_missing_path_exits(self, monkeypatch, tmp_path):
        with pytest.raises(SystemExit):
            self._parse(monkeypatch, ["10.1038/x", "--figures-from", str(tmp_path / "nope")])


class TestCliExtraFigures(TestCliFiguresFrom):
    test_existing_path_is_accepted = test_missing_path_exits = None

    def test_accepted(self, monkeypatch):
        args = self._parse(monkeypatch, ["10.1038/x", "--sources", "all", "--extra-figures", "2a,5b,10"])
        assert args.extra_figures == "2a,5b,10"

    @pytest.mark.parametrize("argv", [["--extra-figures", "nope"],
                                      ["--extra-figures", "2a", "--sources", "tables"]])
    def test_rejected(self, monkeypatch, argv):
        with pytest.raises(SystemExit):
            self._parse(monkeypatch, ["10.1038/x", *argv])

    def test_si_documents_never_get_them(self, monkeypatch):
        import download_and_extract as D
        seen = {}
        monkeypatch.setattr(D, "_extract_one", lambda doi, keys, **kw: seen.setdefault("main", kw) and
                            {"status": "extracted", "output_path": None})
        def fake_si(paper, keys, mode, options, extraction_options, **kw):
            seen["si"] = extraction_options
            return None, []
        monkeypatch.setattr(D, "run_supplementary_extraction", fake_si)
        D._run_download_and_extraction("10.1/x", {}, extra_figures="2a")
        assert seen["main"]["extra_figures"] == "2a"
        assert "extra_figures" not in seen["si"]
