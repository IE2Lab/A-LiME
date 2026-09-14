"""In-text measurements: values a paper states in prose and never plots.

``harvest`` picks the candidate sentences deterministically; ``mine_statements``
turns them into the records defined in ``libs.records``.
"""

from .statements import harvest, mine_statements, statement_score

__all__ = ["harvest", "mine_statements", "statement_score"]
