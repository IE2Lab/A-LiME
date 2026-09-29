"""Lazy local recognition backends."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass
class Prediction:
    smiles: str
    confidence: float | None = None
    token_confidences: list = field(default_factory=list)


class Recognizer(Protocol):
    name: str

    def predict(self, image: Path) -> Prediction: ...


class DecimerRecognizer:
    name = "decimer"

    def __init__(self):
        try:
            from DECIMER import predict_SMILES
        except ImportError as exc:
            raise RuntimeError(
                "DECIMER is unavailable. Install: python -m pip install -e './mol2sm[decimer]'"
            ) from exc
        self._predict = predict_SMILES

    def predict(self, image: Path) -> Prediction:
        smiles, tokens = self._predict(str(image), confidence=True)
        values = [(str(token), float(score)) for token, score in tokens]
        # Conservative diagnostic, not a calibrated probability of correctness.
        confidence = min((v for _, v in values), default=None)
        return Prediction(str(smiles), confidence, values)
