"""SPECTER2 relevance filter for search hits.

A keyword search on OpenAlex/Crossref returns many papers that only share
vocabulary with the topic (catalysis, fuel cells, corrosion, cement …). This
module drops them before the Unpaywall check and the download/extraction
stages, using the title + abstract alone.

Design
------
Each hit is embedded with SPECTER2 (``allenai/specter2_base`` + the ``[PRX]``
proximity adapter) and compared, by cosine similarity, with one short
*prototype paper* per battery chemistry in ``PROTOTYPES``. The proximity
adapter is trained on paper-to-paper closeness (citation neighbours), which is
exactly the question "does this hit read like a battery paper?". A paper is
kept when its best prototype match reaches the configured threshold; the
best-matching chemistry is recorded alongside the score.

Long free-text "criteria" embedded with the ad-hoc query adapter were tried
first and rejected: every electrochemistry paper landed in a narrow 0.72–0.81
band with no usable threshold.

Dependencies
------------
The two SPECTER2 adapters are plain Pfeiffer bottleneck adapters (12 layers ×
768→48→768, ReLU). The ``adapters`` library that ships them pins
``transformers~=4.57``, which conflicts with this project's lock, so the
adapter is applied here directly on a vanilla ``transformers`` ``BertModel``:

    h        = dropout(dense(intermediate))
    residual = h
    h        = LayerNorm(h + attention_out)      # original_ln_before
    h        = up(relu(down(h))) + residual      # bottleneck
    h        = LayerNorm(h + attention_out)      # original_ln_after

Both LayerNorms are the layer's own. This reproduces the ``adapters`` library
output bit-for-bit (verified with max |diff| = 0.0 on transformers 5.3.0).

The model (~440 MB) is downloaded from the Hugging Face Hub on first use and
cached by ``huggingface_hub``; loading takes a few seconds per process.
"""

from __future__ import annotations

import logging
from typing import Iterable

logger = logging.getLogger(__name__)

BASE_MODEL = "allenai/specter2_base"
PAPER_ADAPTER = ("allenai/specter2", "[PRX]")
MAX_LENGTH = 512

# One prototype paper (title, abstract) per canonical chemistry name in
# ``libs.figure.component_names.BATTERY_CHEMISTRIES`` (except "other").
# test_relevance.py checks the two stay in sync.
PROTOTYPES = {
    "lithium-ion": (
        "Electrode materials and electrolytes for lithium-ion batteries",
        "Cathode and anode materials are synthesised and cycled in lithium-ion "
        "coin cells with LiPF6 carbonate electrolyte; capacity retention, rate "
        "capability and Coulombic efficiency are reported.",
    ),
    "lithium-metal": (
        "Electrolyte design for lithium metal batteries",
        "A liquid electrolyte for lithium metal anodes enables reversible lithium "
        "plating and stripping with high Coulombic efficiency, a stable solid "
        "electrolyte interphase and long cycling of Li||Cu and Li||NMC cells.",
    ),
    "lithium-sulfur": (
        "Lithium-sulfur batteries with suppressed polysulfide shuttle",
        "Sulfur cathodes and electrolytes are studied in Li-S cells; polysulfide "
        "dissolution, the shuttle effect, capacity retention and Coulombic "
        "efficiency are examined.",
    ),
    "lithium-air": (
        "Lithium-oxygen batteries: cathode catalysts and electrolytes",
        "Li-O2 cells are cycled with ether electrolytes; discharge product "
        "formation, overpotential and cycle life of the oxygen cathode are "
        "examined.",
    ),
    "lithium-ion-capacitor": (
        "Lithium-ion capacitors combining battery and capacitor electrodes",
        "A lithium-ion capacitor with a pre-lithiated graphite anode and an "
        "activated carbon cathode is assembled; energy density, power density "
        "and cycling stability are reported.",
    ),
    "sodium-ion": (
        "Sodium-ion battery cathode and anode materials",
        "Layered oxide and hard carbon electrodes are cycled in Na-ion coin cells "
        "with NaPF6 electrolyte; capacity, rate performance and cycling "
        "stability are reported.",
    ),
    "sodium-metal": (
        "Electrolytes for sodium metal anodes",
        "Sodium metal plating and stripping in ether electrolytes is studied; "
        "Coulombic efficiency, dendrite growth and the solid electrolyte "
        "interphase on sodium metal are examined.",
    ),
    "sodium-sulfur": (
        "Room-temperature sodium-sulfur batteries",
        "Sulfur cathodes are cycled against sodium in Na-S cells; polysulfide "
        "shuttle, capacity retention and electrolyte effects are examined.",
    ),
    "sodium-air": (
        "Sodium-oxygen batteries",
        "Na-O2 cells with ether electrolytes are cycled; discharge product "
        "chemistry, overpotential and cycle life of the oxygen cathode are "
        "examined.",
    ),
    "potassium-ion": (
        "Potassium-ion battery electrode materials",
        "Anode and cathode materials are cycled in K-ion coin cells with KPF6 "
        "electrolyte; capacity, rate capability and cycling stability are "
        "reported.",
    ),
    "potassium-metal": (
        "Potassium metal anodes and electrolytes",
        "Potassium plating and stripping in ether electrolytes is studied; "
        "dendrite growth, Coulombic efficiency and interphase formation on "
        "potassium metal are examined.",
    ),
    "magnesium-ion": (
        "Magnesium-ion battery cathodes and electrolytes",
        "Mg2+ intercalation cathodes are cycled in magnesium electrolytes; "
        "capacity, kinetics and cycling stability are reported.",
    ),
    "magnesium-metal": (
        "Electrolytes for rechargeable magnesium metal batteries",
        "Reversible magnesium plating and stripping is achieved in a "
        "non-nucleophilic electrolyte; Coulombic efficiency, overpotential and "
        "anodic stability are reported.",
    ),
    "calcium-ion": (
        "Calcium-ion batteries",
        "Calcium electrolytes and intercalation cathodes are studied; reversible "
        "calcium plating and cathode cycling are reported.",
    ),
    "aluminium-ion": (
        "Aluminium-ion batteries with ionic liquid electrolytes",
        "Graphite cathodes are cycled against aluminium in chloroaluminate ionic "
        "liquid electrolytes; capacity, rate capability and cycling stability "
        "are reported.",
    ),
    "dual-ion": (
        "Dual-ion batteries with anion intercalation cathodes",
        "Graphite cathodes intercalating anions and metal anodes are cycled in a "
        "dual-ion cell; electrolyte concentration, capacity and Coulombic "
        "efficiency are reported.",
    ),
    "zinc-ion": (
        "Aqueous zinc-ion battery cathodes and electrolytes",
        "Manganese oxide or vanadium oxide cathodes are cycled in aqueous ZnSO4 "
        "electrolyte; capacity, cycling stability and zinc anode reversibility "
        "are reported.",
    ),
    "zinc-metal": (
        "Zinc metal anodes in aqueous electrolytes",
        "An electrolyte additive suppresses zinc dendrites and hydrogen "
        "evolution; Zn||Zn symmetric cells show long plating/stripping life with "
        "high Coulombic efficiency.",
    ),
    "zinc-air": (
        "Rechargeable zinc-air batteries",
        "Bifunctional oxygen electrocatalysts and zinc anodes are cycled in "
        "zinc-air cells; charge-discharge voltage gap, power density and cycle "
        "life are reported.",
    ),
    "lead-acid": (
        "Lead-acid battery electrodes",
        "Negative and positive plates are cycled in lead-acid cells with "
        "sulfuric acid electrolyte; capacity, sulfation and cycle life under "
        "partial state of charge are reported.",
    ),
    "nickel-metal-hydride": (
        "Nickel-metal hydride batteries",
        "Hydrogen storage alloy anodes and nickel hydroxide cathodes are cycled "
        "in Ni-MH cells with KOH electrolyte; capacity and cycle life are "
        "reported.",
    ),
    "nickel-cadmium": (
        "Nickel-cadmium batteries",
        "Cadmium anodes and nickel hydroxide cathodes are cycled in Ni-Cd cells "
        "with alkaline electrolyte; capacity, memory effect and cycle life are "
        "reported.",
    ),
    "redox-flow": (
        "Redox flow batteries",
        "Vanadium or organic redox-active electrolytes are cycled in a flow "
        "cell; energy efficiency, capacity fade and membrane crossover are "
        "reported.",
    ),
    "supercapacitor": (
        "Electric double-layer supercapacitor electrodes",
        "Porous carbon electrodes are assembled into symmetric supercapacitors; "
        "specific capacitance, rate capability, energy density and cycling "
        "stability are reported.",
    ),
    "pseudocapacitor": (
        "Pseudocapacitive electrode materials",
        "Transition metal oxide or MXene electrodes show surface redox "
        "pseudocapacitance; capacitance, kinetics and cycling stability are "
        "measured.",
    ),
    "hybrid-supercapacitor": (
        "Asymmetric hybrid supercapacitors",
        "A battery-type electrode and a capacitive carbon electrode are combined "
        "in an asymmetric supercapacitor; energy density, power density and "
        "cycle life are reported.",
    ),
}


def paper_text(paper: dict, sep: str) -> str:
    """``title [SEP] abstract`` as SPECTER2 expects; title only if no abstract."""
    title = (paper.get("title") or "").strip()
    abstract = (paper.get("abstract") or "").strip()
    return title + sep + abstract if abstract else title


class Specter2Embedder:
    """SPECTER2 base + proximity adapter on vanilla ``transformers``."""

    def __init__(self, device=None):
        import torch
        from transformers import AutoModel, AutoTokenizer

        self.tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL)
        self.model = AutoModel.from_pretrained(BASE_MODEL).eval()
        self.device = torch.device(
            device or ("cuda" if torch.cuda.is_available() else "cpu")
        )
        self.model.to(self.device)
        self._adapter = self._load_adapter(*PAPER_ADAPTER).to(self.device)
        self._patch_layers()

    def _load_adapter(self, repo, name):
        import torch
        from huggingface_hub import hf_hub_download
        from torch import nn

        state = torch.load(hf_hub_download(repo, "pytorch_adapter.bin"),
                           map_location="cpu")
        cfg = self.model.config
        layers = nn.ModuleList()
        for i in range(cfg.num_hidden_layers):
            prefix = f"bert.encoder.layer.{i}.output.adapters.{name}."
            down_w = state[prefix + "adapter_down.0.weight"]
            down = nn.Linear(cfg.hidden_size, down_w.shape[0])
            up = nn.Linear(down_w.shape[0], cfg.hidden_size)
            down.weight.data = down_w
            down.bias.data = state[prefix + "adapter_down.0.bias"]
            up.weight.data = state[prefix + "adapter_up.weight"]
            up.bias.data = state[prefix + "adapter_up.bias"]
            layers.append(nn.Sequential(down, nn.ReLU(), up))
        return layers.eval()

    def _patch_layers(self):
        """Insert the bottleneck into every ``BertOutput`` (see module doc)."""
        for i, layer in enumerate(self.model.encoder.layer):
            out = layer.output
            bottleneck = self._adapter[i]

            def forward(hidden_states, input_tensor, _out=out, _bn=bottleneck):
                h = _out.dropout(_out.dense(hidden_states))
                residual = h
                h = _out.LayerNorm(h + input_tensor)
                h = _bn(h) + residual
                return _out.LayerNorm(h + input_tensor)

            out.forward = forward

    def embed(self, texts: list[str], batch_size: int = 16):
        """L2-normalised CLS embeddings, ``(len(texts), 768)`` on CPU."""
        import torch
        import torch.nn.functional as F

        chunks = []
        with torch.no_grad():
            for start in range(0, len(texts), batch_size):
                enc = self.tokenizer(
                    texts[start:start + batch_size], padding=True,
                    truncation=True, max_length=MAX_LENGTH, return_tensors="pt",
                    return_token_type_ids=False,
                ).to(self.device)
                cls = self.model(**enc).last_hidden_state[:, 0, :]
                chunks.append(F.normalize(cls, p=2, dim=1).cpu())
        return torch.cat(chunks) if chunks else torch.empty(0, self.model.config.hidden_size)

    def embed_papers(self, papers: Iterable[dict], batch_size: int = 16):
        sep = self.tokenizer.sep_token
        return self.embed([paper_text(p, sep) for p in papers], batch_size)


_embedder = None


def get_embedder() -> Specter2Embedder:
    """Process-wide embedder, loaded on first use."""
    global _embedder
    if _embedder is None:
        logger.info("Loading SPECTER2 (%s + %s) ...", BASE_MODEL, PAPER_ADAPTER[0])
        _embedder = Specter2Embedder()
    return _embedder


def _select_chemistries(chemistries):
    if not chemistries:
        return list(PROTOTYPES)
    unknown = sorted(set(chemistries) - set(PROTOTYPES))
    if unknown:
        raise ValueError(
            f"Unknown chemistries {unknown}. Choose from: {', '.join(PROTOTYPES)}"
        )
    return list(chemistries)


def score_papers(papers: list[dict], chemistries=None, embedder=None) -> list[dict]:
    """Best prototype match per paper.

    Returns one ``{"score": float, "chemistry": str}`` per input, in order.
    ``chemistries`` restricts the prototypes to a subset (default: all).
    """
    if not papers:
        return []
    names = _select_chemistries(chemistries)
    embedder = embedder or get_embedder()
    protos = embedder.embed_papers(
        [{"title": t, "abstract": a} for t, a in (PROTOTYPES[n] for n in names)]
    )
    sims = embedder.embed_papers(papers) @ protos.T          # papers × chemistries
    best, idx = sims.max(dim=1)
    return [
        {"score": float(s), "chemistry": names[int(i)]}
        for s, i in zip(best.tolist(), idx.tolist())
    ]


def filter_relevant(papers: list[dict], threshold: float, chemistries=None,
                    embedder=None) -> tuple[list[dict], list[dict]]:
    """Split ``papers`` into ``(kept, dropped)`` by best prototype similarity.

    Every paper is annotated in place with ``relevance_score`` and
    ``relevance_chemistry`` so the numbers can be inspected afterwards.
    """
    kept, dropped = [], []
    for paper, result in zip(papers, score_papers(papers, chemistries, embedder)):
        paper["relevance_score"] = round(result["score"], 4)
        paper["relevance_chemistry"] = result["chemistry"]
        (kept if result["score"] >= threshold else dropped).append(paper)
    return kept, dropped
