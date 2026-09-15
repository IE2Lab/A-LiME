"""Tests for the SPECTER2 relevance filter.

The unit tests use a fake embedder so they run without transformers or the
model download. The real model is exercised only when
``A_LIME_RUN_MODEL_TESTS=1`` is set (downloads ~440 MB on first run).
"""

import os
import sys
import unittest
from pathlib import Path

SEARCH_PAPER_DIR = Path(__file__).parent
PROJECT_ROOT = SEARCH_PAPER_DIR.parent.parent
for path in (SEARCH_PAPER_DIR, PROJECT_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import relevance  # noqa: E402


class FakeEmbedder:
    """Maps every text onto a fixed unit vector; ``[SEP]`` joins title/abstract.

    ``vectors`` is ``{substring: vector}``; a text gets the vector of the first
    substring it contains, so tests can decide exactly what is close to what.
    """

    def __init__(self, vectors):
        import math

        self.vectors = {}
        for key, vec in vectors.items():
            norm = math.sqrt(sum(v * v for v in vec))
            self.vectors[key] = [v / norm for v in vec]
        self.seen = []

    def embed_papers(self, papers, batch_size=16):
        import torch

        rows = []
        for paper in papers:
            text = relevance.paper_text(paper, "[SEP]")
            self.seen.append(text)
            for key, vec in self.vectors.items():
                if key in text:
                    rows.append(vec)
                    break
            else:
                raise AssertionError(f"no fake vector for {text!r}")
        return torch.tensor(rows)


def _fake():
    # Prototypes: lithium-metal → axis 0, zinc-ion → axis 1, everything else
    # → axis 2. Papers: a Li paper close to axis 0, a Zn paper close to axis
    # 1, and a cement paper close to nothing.
    vectors = {
        "lithium metal batteries": [1, 0, 0],
        "zinc-ion battery cathodes": [0, 1, 0],
        "cement": [0.35, 0.3, 0.2],
        "Fluorinated ether": [0.95, 0.1, 0],
        "Zn anode": [0.1, 0.9, 0],
    }
    # Every other prototype gets axis 2.
    for name, (title, _abstract) in relevance.PROTOTYPES.items():
        vectors.setdefault(title, [0, 0, 1])
    return FakeEmbedder(vectors)


class PrototypeVocabularyTests(unittest.TestCase):
    def test_prototypes_cover_every_battery_chemistry(self):
        from libs.figure.component_names import BATTERY_CHEMISTRIES

        expected = set(BATTERY_CHEMISTRIES) - {"other"}
        self.assertEqual(set(relevance.PROTOTYPES), expected)

    def test_prototypes_have_title_and_abstract(self):
        for name, (title, abstract) in relevance.PROTOTYPES.items():
            self.assertTrue(title.strip(), name)
            self.assertTrue(abstract.strip(), name)


class PaperTextTests(unittest.TestCase):
    def test_title_sep_abstract(self):
        text = relevance.paper_text({"title": "T", "abstract": "A"}, "[SEP]")
        self.assertEqual(text, "T[SEP]A")

    def test_title_only_when_abstract_missing(self):
        self.assertEqual(relevance.paper_text({"title": "T"}, "[SEP]"), "T")
        self.assertEqual(relevance.paper_text({"title": "T", "abstract": "  "}, "[SEP]"), "T")


class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.papers = [
            {"title": "Fluorinated ether electrolyte", "abstract": "Li||Cu cells"},
            {"title": "Additive for the Zn anode", "abstract": "aqueous"},
            {"title": "Pore solution chemistry of cement", "abstract": ""},
        ]

    def test_scores_are_best_prototype_match(self):
        results = relevance.score_papers(self.papers, embedder=_fake())

        self.assertEqual([r["chemistry"] for r in results],
                         ["lithium-metal", "zinc-ion", "lithium-metal"])
        self.assertAlmostEqual(results[0]["score"], 0.95 / (0.95**2 + 0.1**2) ** 0.5, places=5)
        self.assertAlmostEqual(results[1]["score"], 0.9 / (0.9**2 + 0.1**2) ** 0.5, places=5)
        self.assertAlmostEqual(results[2]["score"], 0.35 / (0.35**2 + 0.3**2 + 0.2**2) ** 0.5, places=5)

    def test_filter_splits_and_annotates(self):
        kept, dropped = relevance.filter_relevant(self.papers, 0.9, embedder=_fake())

        self.assertEqual([p["title"] for p in kept],
                         ["Fluorinated ether electrolyte", "Additive for the Zn anode"])
        self.assertEqual([p["title"] for p in dropped], ["Pore solution chemistry of cement"])
        for paper in self.papers:
            self.assertIn("relevance_score", paper)
            self.assertIn("relevance_chemistry", paper)
        self.assertEqual(dropped[0]["relevance_chemistry"], "lithium-metal")

    def test_chemistry_subset_limits_prototypes(self):
        embedder = _fake()
        results = relevance.score_papers(self.papers, chemistries=["zinc-ion"],
                                         embedder=embedder)

        self.assertEqual({r["chemistry"] for r in results}, {"zinc-ion"})
        # Only the one prototype was embedded (first call), then the papers.
        self.assertEqual(embedder.seen[0].split("[SEP]")[0],
                         relevance.PROTOTYPES["zinc-ion"][0])
        self.assertEqual(len(embedder.seen), 1 + len(self.papers))
        # The Li paper is now far from every prototype.
        self.assertLess(results[0]["score"], 0.2)

    def test_unknown_chemistry_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown chemistries \\['lithium-plasma'\\]"):
            relevance.score_papers(self.papers, chemistries=["lithium-plasma"],
                                   embedder=_fake())

    def test_empty_input(self):
        self.assertEqual(relevance.score_papers([], embedder=_fake()), [])
        self.assertEqual(relevance.filter_relevant([], 0.9, embedder=_fake()), ([], []))


@unittest.skipUnless(os.environ.get("A_LIME_RUN_MODEL_TESTS"),
                     "set A_LIME_RUN_MODEL_TESTS=1 to run the real SPECTER2 model")
class RealModelTests(unittest.TestCase):
    def test_battery_papers_outscore_off_topic_ones(self):
        papers = [
            {"title": "Fluorinated ether electrolyte for stable lithium-metal batteries",
             "abstract": "A fluorinated ether liquid electrolyte enables reversible lithium "
                         "plating and stripping with high Coulombic efficiency."},
            {"title": "Zinc-ion battery with aqueous electrolyte additive for dendrite-free zinc anodes",
             "abstract": "An aqueous ZnSO4 electrolyte additive suppresses zinc dendrites and "
                         "hydrogen evolution over 2000 h of Zn plating/stripping."},
            {"title": "Platinum nanoparticle catalysts for oxygen reduction in PEM fuel cells",
             "abstract": "Carbon-supported Pt nanoparticles are evaluated for oxygen reduction "
                         "in a proton exchange membrane fuel cell."},
            {"title": "Photocatalytic water splitting on TiO2 nanotubes",
             "abstract": "Anodised TiO2 nanotube arrays are used for hydrogen evolution under UV light."},
        ]
        results = relevance.score_papers(papers)

        self.assertEqual(results[0]["chemistry"], "lithium-metal")
        self.assertIn(results[1]["chemistry"], {"zinc-ion", "zinc-metal"})
        self.assertGreater(min(results[0]["score"], results[1]["score"]),
                           max(results[2]["score"], results[3]["score"]))


if __name__ == "__main__":
    unittest.main()
