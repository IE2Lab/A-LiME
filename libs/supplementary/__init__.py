"""Supplementary acquisition, independent of scientific extraction and LLMs."""

from .models import Policy
from .service import collect, collect_optional

__all__ = ["Policy", "collect", "collect_optional"]
